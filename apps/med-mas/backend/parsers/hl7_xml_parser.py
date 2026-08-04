"""
backend.parsers.hl7_xml_parser
------------------------------

HL7 v3 CDA / 中国电子病历共享文档规范 (WS 445 / GB/T 17538) XML 文书解析。
对标 ARCHITECTURE.md §四：``lxml``。

设计目标
~~~~~~~~
**零遗漏地读取 XML 中的全部临床相关信息**，供 Specialist Agent 派发给
LLM 做异常特征抽取。

覆盖的 CDA 结构
~~~~~~~~~~~~~~~
1. **文档元信息**：templateId / doc code / title / effectiveTime / id
2. **患者信息**：住院号、门诊号、报告单号、身份证、姓名、性别、年龄、
   民族、婚姻、职业、住址、电话
3. **就诊信息**：入院时间、病床、病房、**科室 / 病区**、医院
4. **作者与签名**：author、legalAuthenticator、authenticator、informant、
   custodian
5. **章节**：section 完整元信息（code + codeSystem + title + text）
6. **entry 四种 kind**：
   - ``observation``（单值或带 entryRelationship 嵌套）
   - ``organizer(BATTERY)``（血压等多分量组合）
   - ``organizer(CLUSTER)``（**化验项目**，3-component 结构）
   - ``procedure``（手术记录）
7. **value 全部 xsi:type**：ST / PQ / REAL / BL / CD / TS / IVL_TS

铁律
~~~~
- 保留 :func:`parse_file` / :func:`parse_bytes` / :func:`parse_directory`
  三个对外 API 与旧版签名一致
- 保留 ``parsed["title"] / doc_type / patient_id / sections`` 字段名以维持
  向后兼容；新增字段全部为 additive
- 每个 entry 附带一行 ``raw_summary`` 供 Specialist Agent 直接拼中文 prompt
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from lxml import etree

from backend.core.state import RawXmlDocument
from backend.utils.logger import get_logger

logger = get_logger(__name__)

HL7_V3_NS = "urn:hl7-org:v3"
XSI_NS = "http://www.w3.org/2001/XMLSchema-instance"
_NS_PREFIX = "{" + HL7_V3_NS + "}"
_XSI_TYPE = "{" + XSI_NS + "}type"


# ---------------------------------------------------------------------------
# 公开 API
# ---------------------------------------------------------------------------
def parse_file(path: Union[str, Path]) -> RawXmlDocument:
    """解析单个 HL7 CDA XML 文件为 :class:`RawXmlDocument`。"""

    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"XML file not found: {p}")
    return _parse_bytes(p.read_bytes(), source_path=str(p))


def parse_bytes(content: bytes, *, source_hint: Optional[str] = None) -> RawXmlDocument:
    """解析字节流为 :class:`RawXmlDocument`。适合来自 API 上传的场景。"""

    return _parse_bytes(content, source_path=source_hint or "<bytes>")


def parse_directory(dir_path: Union[str, Path], *, pattern: str = "*.xml") -> List[RawXmlDocument]:
    """遍历目录，按顺序解析所有匹配的 XML；单个失败不影响其他。"""

    d = Path(dir_path)
    if not d.exists() or not d.is_dir():
        raise FileNotFoundError(f"directory not found: {d}")

    results: List[RawXmlDocument] = []
    failures: List[str] = []
    for path in sorted(d.rglob(pattern)):
        try:
            results.append(parse_file(path))
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "hl7_xml_parser.file failed",
                extra={
                    "path": str(path),
                    "exc_type": type(exc).__name__,
                    "exc": str(exc)[:200],
                },
            )
            failures.append(str(path))

    logger.info(
        "hl7_xml_parser.directory done",
        extra={
            "dir": str(d),
            "n_parsed": len(results),
            "n_failed": len(failures),
        },
    )
    return results


# ---------------------------------------------------------------------------
# XPath 辅助（使用 Clark notation，不依赖 lxml namespaces 参数）
# ---------------------------------------------------------------------------
def _find(elem: etree._Element, path: str) -> Optional[etree._Element]:
    """先按 hl7 命名空间路径找，找不到再退回无命名空间。"""

    ns_path = _apply_ns(path, with_ns=True)
    node = elem.find(ns_path)
    if node is not None:
        return node
    return elem.find(_apply_ns(path, with_ns=False))


def _findall(elem: etree._Element, path: str) -> List[etree._Element]:
    ns_path = _apply_ns(path, with_ns=True)
    nodes = elem.findall(ns_path)
    if nodes:
        return nodes
    return elem.findall(_apply_ns(path, with_ns=False))


def _apply_ns(path: str, *, with_ns: bool) -> str:
    if not with_ns:
        return path
    parts = path.split("/")
    out = []
    for seg in parts:
        if not seg or seg == "." or seg.startswith("@") or "{" in seg:
            out.append(seg)
            continue
        if "[" in seg:
            head, rest = seg.split("[", 1)
            if head:
                head = _NS_PREFIX + head
            out.append(head + "[" + rest)
        else:
            out.append(_NS_PREFIX + seg)
    return "/".join(out)


def _local_name(elem: etree._Element) -> str:
    """取 element 的裸标签名（去掉命名空间前缀）。"""

    tag = elem.tag
    if isinstance(tag, str) and "}" in tag:
        return tag.split("}", 1)[1]
    return str(tag)


def _stringify(node: Optional[etree._Element]) -> Optional[str]:
    if node is None:
        return None
    txt = "".join(node.itertext()).strip()
    return txt or None


# ---------------------------------------------------------------------------
# 值提取：按 xsi:type 分派
# ---------------------------------------------------------------------------
def _extract_value(value_elem: Optional[etree._Element]) -> Dict[str, Any]:
    """按 xsi:type 抽取 <value> 元素，返回统一 dict。

    支持类型：ST / PQ / REAL / BL / CD / TS / IVL_TS。未识别类型走
    ``UNKNOWN``，尽量把 attrs + itertext 都留下。
    """

    if value_elem is None:
        return {"value_type": None, "value": None, "unit": None}

    # 提取 xsi:type，可能形如 "ST" / "hl7:ST" / "urn:hl7-org:v3:ST"
    raw_type = value_elem.get(_XSI_TYPE) or value_elem.get("type") or ""
    vt = raw_type.split(":")[-1].upper() if raw_type else ""

    if vt == "ST":
        return {
            "value_type": "ST",
            "value": _stringify(value_elem),
            "unit": None,
        }

    if vt == "PQ":
        return {
            "value_type": "PQ",
            "value": value_elem.get("value"),
            "unit": value_elem.get("unit"),
        }

    if vt == "REAL":
        v = value_elem.get("value")
        return {
            "value_type": "REAL",
            "value": v,
            "unit": None,
        }

    if vt == "INT":
        return {
            "value_type": "INT",
            "value": value_elem.get("value"),
            "unit": None,
        }

    if vt == "BL":
        raw = value_elem.get("value")
        parsed_bool: Optional[bool]
        if raw is None:
            parsed_bool = None
        else:
            parsed_bool = raw.strip().lower() == "true"
        return {
            "value_type": "BL",
            "value": parsed_bool,
            "unit": None,
            "raw_bool": raw,
        }

    if vt == "CD":
        return {
            "value_type": "CD",
            "value": value_elem.get("code"),   # value 用 code 便于 LLM 直接读
            "code": value_elem.get("code"),
            "cd_display": value_elem.get("displayName"),
            "cd_code_system": value_elem.get("codeSystem"),
            "cd_code_system_name": value_elem.get("codeSystemName"),
            "unit": None,
        }

    if vt == "TS":
        return {
            "value_type": "TS",
            "value": value_elem.get("value"),
            "unit": None,
        }

    if vt == "IVL_TS":
        low_node = _find(value_elem, "./low")
        high_node = _find(value_elem, "./high")
        low = low_node.get("value") if low_node is not None else None
        high = high_node.get("value") if high_node is not None else None
        summary = None
        if low or high:
            summary = f"{low or '?'}~{high or '?'}"
        return {
            "value_type": "IVL_TS",
            "value": summary,
            "low": low,
            "high": high,
            "unit": None,
        }

    # 未知或空 xsi:type：兜底
    fallback_val = value_elem.get("value") or _stringify(value_elem)
    return {
        "value_type": vt or "UNKNOWN",
        "value": fallback_val,
        "unit": value_elem.get("unit"),
    }


def _extract_effective_time(node: Optional[etree._Element]) -> Optional[str]:
    """把 effectiveTime 元素抽成一个可读字符串。支持点值或区间。"""

    if node is None:
        return None
    direct = node.get("value")
    if direct:
        return direct
    low_node = _find(node, "./low")
    high_node = _find(node, "./high")
    low = low_node.get("value") if low_node is not None else None
    high = high_node.get("value") if high_node is not None else None
    if low or high:
        return f"{low or '?'}~{high or '?'}"
    return None


def _extract_code(code_elem: Optional[etree._Element]) -> Dict[str, Optional[str]]:
    if code_elem is None:
        return {"code": None, "code_display": None, "code_system": None,
                "code_system_name": None}
    return {
        "code": code_elem.get("code"),
        "code_display": code_elem.get("displayName"),
        "code_system": code_elem.get("codeSystem"),
        "code_system_name": code_elem.get("codeSystemName"),
    }


# ---------------------------------------------------------------------------
# 文档级元信息
# ---------------------------------------------------------------------------
def _parse_document_meta(root: etree._Element) -> Dict[str, Any]:
    template_id_node = _find(root, "./templateId")
    id_node = _find(root, "./id")
    code_node = _find(root, "./code")
    title_node = _find(root, "./title")
    eff_node = _find(root, "./effectiveTime")
    conf_node = _find(root, "./confidentialityCode")
    lang_node = _find(root, "./languageCode")
    set_id_node = _find(root, "./setId")
    ver_node = _find(root, "./versionNumber")

    title_text = _stringify(title_node)
    return {
        "template_id": template_id_node.get("root") if template_id_node is not None else None,
        "template_id_extension": template_id_node.get("extension") if template_id_node is not None else None,
        "id": {
            "root": id_node.get("root") if id_node is not None else None,
            "extension": id_node.get("extension") if id_node is not None else None,
        },
        "doc_code": code_node.get("code") if code_node is not None else None,
        "doc_type": _detect_doc_type(code_node, title_text),
        "doc_code_display": code_node.get("displayName") if code_node is not None else None,
        "doc_code_system": code_node.get("codeSystem") if code_node is not None else None,
        "doc_code_system_name": code_node.get("codeSystemName") if code_node is not None else None,
        "title": title_text,
        "effective_time": eff_node.get("value") if eff_node is not None else None,
        "confidentiality": conf_node.get("code") if conf_node is not None else None,
        "confidentiality_display": conf_node.get("displayName") if conf_node is not None else None,
        "language_code": lang_node.get("code") if lang_node is not None else None,
        "set_id": {
            "root": set_id_node.get("root") if set_id_node is not None else None,
            "extension": set_id_node.get("extension") if set_id_node is not None else None,
        },
        "version_number": ver_node.get("value") if ver_node is not None else None,
    }


def _detect_doc_type(doc_code_elem: Optional[etree._Element], title: Optional[str]) -> str:
    """根据 <code> 或 <title> 推断文书类型。"""

    if doc_code_elem is not None:
        for attr in ("displayName", "code"):
            v = doc_code_elem.get(attr)
            if v:
                return v
    if title:
        return title.strip()
    return "unknown"


# ---------------------------------------------------------------------------
# 患者信息
# ---------------------------------------------------------------------------
# CDA <id root> 的 OID 约定（国标）
_OID_INPATIENT_NO = "2.16.156.10011.1.12"   # 住院号
_OID_OUTPATIENT_NO = "2.16.156.10011.1.11"  # 门（急）诊号
_OID_REPORT_NO = "2.16.156.10011.1.32"      # 检查报告单号
_OID_REQUEST_NO = "2.16.156.10011.1.24"     # 电子申请单编号
_OID_SPECIMEN_NO = "2.16.156.10011.1.14"    # 标本编号
_OID_ID_CARD = "2.16.156.10011.1.3"         # 身份证号


def _parse_patient(root: etree._Element) -> Dict[str, Any]:
    record_target = _find(root, "./recordTarget")
    if record_target is None:
        return {}

    patient_role = _find(record_target, "./patientRole")
    if patient_role is None:
        return {}

    # 按 OID 拾取各类 id
    ids: Dict[str, Optional[str]] = {
        "inpatient_no": None,
        "outpatient_no": None,
        "report_no": None,
        "request_no": None,
        "specimen_no": None,
        "id_card": None,
    }
    for id_elem in _findall(patient_role, "./id"):
        root_oid = id_elem.get("root") or ""
        ext = id_elem.get("extension")
        if root_oid == _OID_INPATIENT_NO:
            ids["inpatient_no"] = ext
        elif root_oid == _OID_OUTPATIENT_NO:
            ids["outpatient_no"] = ext
        elif root_oid == _OID_REPORT_NO:
            ids["report_no"] = ext
        elif root_oid == _OID_REQUEST_NO:
            ids["request_no"] = ext
        elif root_oid == _OID_SPECIMEN_NO:
            ids["specimen_no"] = ext

    # patient/id 里的身份证号
    patient_elem = _find(patient_role, "./patient")
    if patient_elem is not None:
        for id_elem in _findall(patient_elem, "./id"):
            root_oid = id_elem.get("root") or ""
            if root_oid == _OID_ID_CARD:
                ids["id_card"] = id_elem.get("extension")

    # 患者类型
    patient_type: Optional[str] = None
    pt_node = _find(patient_role, "./patientType/patienttypeCode")
    if pt_node is not None:
        patient_type = pt_node.get("displayName") or pt_node.get("code")

    # 地址（多层次结构）
    addr_dict: Dict[str, Optional[str]] = {}
    addr_node = _find(patient_role, "./addr")
    if addr_node is not None:
        for child in addr_node:
            addr_dict[_local_name(child)] = _stringify(child) or ""

    telecom_node = _find(patient_role, "./telecom")
    telecom = telecom_node.get("value") if telecom_node is not None else None

    # patient 里的人口学信息
    demo: Dict[str, Any] = {}
    if patient_elem is not None:
        name_node = _find(patient_elem, "./name")
        demo["name"] = _stringify(name_node)

        for field_name, tag_name in [
            ("gender", "administrativeGenderCode"),
            ("marital", "maritalStatusCode"),
            ("ethnic", "ethnicGroupCode"),
            ("nationality", "nationalityCode"),
            ("birthplace", "birthplace"),
        ]:
            node = _find(patient_elem, f"./{tag_name}")
            if node is None:
                continue
            demo[field_name] = node.get("displayName") or _stringify(node)
            demo[f"{field_name}_code"] = node.get("code")

        age_node = _find(patient_elem, "./age")
        if age_node is not None:
            demo["age"] = {
                "value": _safe_int(age_node.get("value")),
                "unit": age_node.get("unit"),
            }

        birth_node = _find(patient_elem, "./birthTime")
        if birth_node is not None:
            demo["birth_time"] = birth_node.get("value")

        occ_node = _find(patient_elem, "./occupation/occupationCode")
        if occ_node is not None:
            demo["occupation"] = occ_node.get("displayName") or _stringify(occ_node)
            demo["occupation_code"] = occ_node.get("code")

    return {
        **ids,
        "patient_type": patient_type,
        "address_raw": addr_dict or None,
        "telecom": telecom,
        **demo,
    }


def _safe_int(v: Optional[str]) -> Optional[int]:
    if v is None:
        return None
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# 就诊信息（病床/病房/科室/病区/医院）
# ---------------------------------------------------------------------------
# 国标 encompassingEncounter 里的 OID 约定
_OID_BED = "2.16.156.10011.1.22"        # 病床号
_OID_WARD = "2.16.156.10011.1.21"       # 病房号
_OID_DEPT = "2.16.156.10011.1.26"       # 科室
_OID_DISTRICT = "2.16.156.10011.1.27"   # 病区
_OID_HOSPITAL = "2.16.156.10011.1.5"    # 医院


def _parse_encounter(root: etree._Element) -> Dict[str, Any]:
    enc = _find(root, "./componentOf/encompassingEncounter")
    if enc is None:
        return {}

    admission_time_node = _find(enc, "./effectiveTime")
    admission_time = _extract_effective_time(admission_time_node)

    result: Dict[str, Any] = {"admission_time": admission_time}

    # 递归遍历所有 wholeOrganization 节点，按 OID 分派
    for org in enc.iter():
        if _local_name(org) != "wholeOrganization":
            continue
        id_node = _find(org, "./id")
        if id_node is None:
            continue
        root_oid = id_node.get("root") or ""
        ext = id_node.get("extension")
        if not ext:
            continue
        if root_oid == _OID_BED:
            result["bed_no"] = ext
        elif root_oid == _OID_WARD:
            result["ward_no"] = ext
        elif root_oid == _OID_DEPT:
            result["department"] = ext
        elif root_oid == _OID_DISTRICT:
            result["district"] = ext
        elif root_oid == _OID_HOSPITAL:
            result["hospital"] = ext

    return result


# ---------------------------------------------------------------------------
# 作者 / 签名 / 陈述者
# ---------------------------------------------------------------------------
def _parse_authors(root: etree._Element) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for author in _findall(root, "./author"):
        time_node = _find(author, "./time")
        assigned = _find(author, "./assignedAuthor")
        entry: Dict[str, Any] = {"time": time_node.get("value") if time_node is not None else None}
        if assigned is not None:
            id_node = _find(assigned, "./id")
            entry["id_root"] = id_node.get("root") if id_node is not None else None
            entry["id_extension"] = id_node.get("extension") if id_node is not None else None
            name_node = _find(assigned, "./assignedPerson/name")
            entry["name"] = _stringify(name_node)
        out.append(entry)
    return out


def _parse_authenticators(root: etree._Element) -> List[Dict[str, Any]]:
    """收集 legalAuthenticator + 所有 authenticator，按 role（code.displayName）标注。"""

    out: List[Dict[str, Any]] = []
    for tag in ("legalAuthenticator", "authenticator"):
        for auth in _findall(root, f"./{tag}"):
            time_node = _find(auth, "./time")
            assigned = _find(auth, "./assignedEntity")
            role: Optional[str] = None
            id_ext: Optional[str] = None
            id_root: Optional[str] = None
            name: Optional[str] = None
            if assigned is not None:
                code_node = _find(assigned, "./code")
                if code_node is not None:
                    role = code_node.get("displayName") or code_node.get("code")
                id_node = _find(assigned, "./id")
                if id_node is not None:
                    id_ext = id_node.get("extension")
                    id_root = id_node.get("root")
                name_node = _find(assigned, "./assignedPerson/name")
                name = _stringify(name_node)
            out.append({
                "kind": tag,
                "role": role,
                "time": time_node.get("value") if time_node is not None else None,
                "id_extension": id_ext,
                "id_root": id_root,
                "name": name,
            })
    return out


def _parse_informant(root: etree._Element) -> Optional[Dict[str, Any]]:
    inf = _find(root, "./informant")
    if inf is None:
        return None
    assigned = _find(inf, "./assignedEntity")
    if assigned is None:
        return None
    code_node = _find(assigned, "./code")
    id_node = _find(assigned, "./id")
    name_node = _find(assigned, "./assignedPerson/name")
    return {
        "relation": code_node.get("displayName") if code_node is not None else None,
        "relation_code": code_node.get("code") if code_node is not None else None,
        "id_extension": id_node.get("extension") if id_node is not None else None,
        "name": _stringify(name_node),
    }


def _parse_custodian(root: etree._Element) -> Optional[Dict[str, Any]]:
    custodian = _find(root, "./custodian/assignedCustodian/representedCustodianOrganization")
    if custodian is None:
        return None
    id_node = _find(custodian, "./id")
    name_node = _find(custodian, "./name")
    return {
        "id_extension": id_node.get("extension") if id_node is not None else None,
        "name": _stringify(name_node),
    }


def _parse_requesting_facility(root: etree._Element) -> Optional[Dict[str, Any]]:
    """检查申请机构（只有检查/检验报告有）。"""

    part = _find(root, "./participant")
    if part is None:
        return None
    scoping = _find(part, "./associatedEntity/scopingOrganization")
    if scoping is None:
        return None
    id_node = _find(scoping, "./id")
    name_node = _find(scoping, "./name")
    return {
        "org_id_root": id_node.get("root") if id_node is not None else None,
        "org_id_extension": id_node.get("extension") if id_node is not None else None,
        "org_name": _stringify(name_node),
    }


# ---------------------------------------------------------------------------
# Entry / Observation / Organizer / Procedure
# ---------------------------------------------------------------------------
_LAB_ITEM_CODE_DISPLAY = "检验项目代码"
_LAB_VALUE_DISPLAY = "检验定量结果"
_LAB_RESULT_CODE_DISPLAY = "检验结果代码"
_LAB_SPECIMEN_DISPLAY = "标本类别"
_LAB_STATUS_DISPLAY = "标本状态"
_LAB_UNIT_DISPLAY = "检查定量结果计量单位"


def _parse_observation(obs_elem: etree._Element) -> Dict[str, Any]:
    """完整抽取一个 <observation>：code + value + effectiveTime + 递归 entryRelationship。"""

    code_info = _extract_code(_find(obs_elem, "./code"))
    value_elem = _find(obs_elem, "./value")
    value_info = _extract_value(value_elem) if value_elem is not None else {}
    eff = _extract_effective_time(_find(obs_elem, "./effectiveTime"))

    related: List[Dict[str, Any]] = []
    for er in _findall(obs_elem, "./entryRelationship"):
        # entryRelationship 里可能嵌套 observation / organizer / procedure
        for child in er:
            local = _local_name(child)
            if local == "observation":
                related.append({"kind": "observation", **_parse_observation(child)})
            elif local == "organizer":
                related.append({"kind": "organizer", **_parse_organizer(child)})
            elif local == "procedure":
                related.append({"kind": "procedure", **_parse_procedure(child)})

    result: Dict[str, Any] = {
        "kind": "observation",
        **code_info,
        **value_info,
        "effective_time": eff,
        "related": related,
    }
    result["raw_summary"] = _summarize_observation(result)
    return result


def _parse_organizer(org_elem: etree._Element) -> Dict[str, Any]:
    class_code = org_elem.get("classCode") or ""
    code_info = _extract_code(_find(org_elem, "./code"))
    eff = _extract_effective_time(_find(org_elem, "./effectiveTime"))

    components: List[Dict[str, Any]] = []
    for comp in _findall(org_elem, "./component"):
        for child in comp:
            local = _local_name(child)
            if local == "observation":
                components.append(_parse_observation(child))
            elif local == "organizer":
                components.append(_parse_organizer(child))
            elif local == "procedure":
                components.append(_parse_procedure(child))

    result: Dict[str, Any] = {
        "kind": "organizer",
        "class_code": class_code,
        **code_info,
        "effective_time": eff,
        "components": components,
    }

    # 特殊化处理
    if class_code == "BATTERY":
        result.update(_flatten_battery(components))
    elif class_code == "CLUSTER":
        result.update(_flatten_cluster(components))

    result["raw_summary"] = _summarize_organizer(result)
    return result


def _parse_procedure(proc_elem: etree._Element) -> Dict[str, Any]:
    code_info = _extract_code(_find(proc_elem, "./code"))
    eff = _extract_effective_time(_find(proc_elem, "./effectiveTime"))
    target_node = _find(proc_elem, "./targetSiteCode")
    target: Dict[str, Optional[str]] = {}
    if target_node is not None:
        target = {
            "target_site_code": target_node.get("code"),
            "target_site_display": target_node.get("displayName"),
        }

    related: List[Dict[str, Any]] = []
    for er in _findall(proc_elem, "./entryRelationship"):
        for child in er:
            local = _local_name(child)
            if local == "observation":
                related.append({"kind": "observation", **_parse_observation(child)})
            elif local == "organizer":
                related.append({"kind": "organizer", **_parse_organizer(child)})
            elif local == "procedure":
                related.append({"kind": "procedure", **_parse_procedure(child)})

    result: Dict[str, Any] = {
        "kind": "procedure",
        **code_info,
        **target,
        "effective_time": eff,
        "related": related,
    }
    result["raw_summary"] = _summarize_procedure(result)
    return result


def _parse_entry(entry_elem: etree._Element) -> Optional[Dict[str, Any]]:
    """Entry 分派器：识别第一个直接子节点（observation/organizer/procedure/…）。"""

    for child in entry_elem:
        local = _local_name(child)
        if local == "observation":
            return _parse_observation(child)
        if local == "organizer":
            return _parse_organizer(child)
        if local == "procedure":
            return _parse_procedure(child)
        if local == "substanceAdministration":
            # 用药记录：先按 procedure 通用结构处理，后续可专化
            proc = _parse_procedure(child)
            proc["kind"] = "substanceAdministration"
            return proc
        if local == "supply":
            return {"kind": "supply", "raw_summary": "（supply 记录，未展开）"}
        if local == "encounter":
            return {"kind": "encounter", "raw_summary": "（encounter 记录，未展开）"}
    return None


# ---------------------------------------------------------------------------
# Section
# ---------------------------------------------------------------------------
@dataclass
class _Section:
    code: Optional[str] = None
    code_display: Optional[str] = None
    code_system: Optional[str] = None
    code_system_name: Optional[str] = None
    title: Optional[str] = None
    text: str = ""
    entries: List[Dict[str, Any]] = field(default_factory=list)


def _parse_section(section_elem: etree._Element) -> _Section:
    """从 CDA <section> 提取 code + title + narrative text + entries。"""

    sec = _Section()
    code_node = _find(section_elem, "./code")
    if code_node is not None:
        sec.code = code_node.get("code")
        sec.code_display = code_node.get("displayName")
        sec.code_system = code_node.get("codeSystem")
        sec.code_system_name = code_node.get("codeSystemName")

    title_node = _find(section_elem, "./title")
    sec.title = _stringify(title_node) if title_node is not None else None

    text_node = _find(section_elem, "./text")
    if text_node is not None:
        sec.text = " ".join(
            t.strip() for t in text_node.itertext() if t and t.strip()
        )

    for entry in _findall(section_elem, "./entry"):
        parsed_entry = _parse_entry(entry)
        if parsed_entry:
            sec.entries.append(parsed_entry)

    return sec


# ---------------------------------------------------------------------------
# 展平 / 摘要
# ---------------------------------------------------------------------------
def _flatten_battery(components: List[Dict[str, Any]]) -> Dict[str, Any]:
    """血压这类 BATTERY 组合：把两个数值 component 合成 '129/81 mmHg'。"""

    numeric_parts: List[str] = []
    unit: Optional[str] = None
    named_values: Dict[str, str] = {}
    for c in components:
        if c.get("kind") != "observation":
            continue
        v = c.get("value")
        u = c.get("unit")
        display = c.get("code_display") or ""
        if v is not None:
            numeric_parts.append(str(v))
            if u:
                unit = u
            if display:
                named_values[display] = f"{v}{' ' + u if u else ''}".strip()
    cardinal = None
    if len(numeric_parts) >= 2 and unit:
        cardinal = f"{'/'.join(numeric_parts)} {unit}"
    elif len(numeric_parts) >= 2:
        cardinal = "/".join(numeric_parts)
    return {
        "cardinal_value": cardinal,
        "named_values": named_values or None,
    }


def _flatten_cluster(components: List[Dict[str, Any]]) -> Dict[str, Any]:
    """化验 CLUSTER 组合：把 3 个 component 展平成一条化验记录。

    典型结构：
      component[0]  observation "检验项目代码" ST=5093 + entryRelationship(标本类别, 标本状态)
      component[1]  observation "检验定量结果" REAL=5.0  + entryRelationship(计量单位)
      component[2]  observation "检验结果代码" CD  code=PH
    """

    item_code_id: Optional[str] = None
    specimen: Optional[str] = None
    specimen_time: Optional[str] = None
    status: Optional[str] = None
    value: Optional[str] = None
    unit: Optional[str] = None
    result_code: Optional[str] = None
    result_code_display: Optional[str] = None
    effective_time: Optional[str] = None

    for c in components:
        if c.get("kind") != "observation":
            continue
        display = c.get("code_display") or ""

        if display == _LAB_ITEM_CODE_DISPLAY:
            item_code_id = _stringify_value(c)
            effective_time = c.get("effective_time") or effective_time
            for r in c.get("related") or []:
                r_display = r.get("code_display") or ""
                if r_display == _LAB_SPECIMEN_DISPLAY:
                    specimen = _stringify_value(r)
                    specimen_time = r.get("effective_time") or specimen_time
                elif r_display == _LAB_STATUS_DISPLAY:
                    status = _stringify_value(r)

        elif display == _LAB_VALUE_DISPLAY:
            value = _stringify_value(c)
            for r in c.get("related") or []:
                r_display = r.get("code_display") or ""
                if r_display == _LAB_UNIT_DISPLAY:
                    unit = _stringify_value(r)

        elif display == _LAB_RESULT_CODE_DISPLAY:
            result_code = c.get("code") or c.get("value")
            result_code_display = c.get("cd_display")

    return {
        "flattened": {
            "item_code_id": item_code_id,      # 内部 ID（5093/5103/...）
            "item_code": result_code,            # 真实缩写（LEU/PH/cTnI/APTT/...）
            "item_code_display": result_code_display,
            "value": value,
            "unit": unit,
            "specimen": specimen,
            "specimen_time": specimen_time,
            "status": status,
            "effective_time": effective_time,
        }
    }


def _stringify_value(entry: Dict[str, Any]) -> Optional[str]:
    """把一个 entry 的 value 值转为可读字符串。"""

    v = entry.get("value")
    if v is None:
        return None
    if isinstance(v, bool):
        return "是" if v else "否"
    return str(v)


def _summarize_observation(obs: Dict[str, Any]) -> str:
    display = obs.get("code_display") or obs.get("code") or "observation"
    value = _stringify_value(obs) or ""
    unit = obs.get("unit") or ""

    # CD 类型：值 + displayName
    if obs.get("value_type") == "CD":
        cd_disp = obs.get("cd_display") or ""
        if cd_disp and cd_disp not in ("z", ""):
            value = f"{value or ''} ({cd_disp})".strip()

    parts: List[str] = []
    if value or unit:
        parts.append(f"{display} = {value}{' ' + unit if unit else ''}".strip())
    else:
        parts.append(f"{display}: (空)")

    for r in obs.get("related") or []:
        r_summary = r.get("raw_summary") or ""
        if r_summary:
            parts.append(f"  · {r_summary}")

    return "\n".join(parts)


def _summarize_organizer(org: Dict[str, Any]) -> str:
    class_code = org.get("class_code") or ""

    if class_code == "BATTERY":
        cardinal = org.get("cardinal_value")
        display = org.get("code_display") or "复合值"
        if cardinal:
            return f"{display} = {cardinal}"
        # 展开 named_values
        nv = org.get("named_values") or {}
        return " / ".join(f"{k}={v}" for k, v in nv.items()) or f"{display}: (空)"

    if class_code == "CLUSTER":
        f = org.get("flattened") or {}
        item = f.get("item_code") or f.get("item_code_id") or "化验项"
        value = f.get("value") or ""
        unit = f.get("unit") or ""
        specimen = f.get("specimen") or ""
        parts = [f"{item} = {value}{' ' + unit if unit else ''}".strip()]
        if specimen:
            parts.append(f"({specimen})")
        return " ".join(parts).strip()

    # 未特化的 organizer：展开所有 component 摘要
    comp_summaries = [c.get("raw_summary", "") for c in org.get("components") or []]
    return " | ".join(s for s in comp_summaries if s)


def _summarize_procedure(proc: Dict[str, Any]) -> str:
    display = proc.get("code_display") or proc.get("code") or "手术"
    eff = proc.get("effective_time") or ""
    target = proc.get("target_site_display") or ""
    header = f"手术: {display}"
    if target and target != "-":
        header += f" (部位: {target})"
    if eff:
        header += f" @ {eff}"
    related_summaries = [r.get("raw_summary", "") for r in proc.get("related") or []]
    lines = [header] + [f"  · {s}" for s in related_summaries if s]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------
def _parse_bytes(content: bytes, *, source_path: str) -> RawXmlDocument:
    parser = etree.XMLParser(
        recover=True,
        remove_blank_text=True,
        huge_tree=False,
        resolve_entities=False,  # 防 XXE
    )
    root = etree.fromstring(content, parser=parser)
    if root is None:
        raise ValueError(f"lxml failed to build tree: {source_path}")

    meta = _parse_document_meta(root)
    patient = _parse_patient(root)
    encounter = _parse_encounter(root)
    authors = _parse_authors(root)
    authenticators = _parse_authenticators(root)
    informant = _parse_informant(root)
    custodian = _parse_custodian(root)
    requesting_facility = _parse_requesting_facility(root)

    sections_raw = _findall(root, ".//component/section")
    sections: List[Dict[str, Any]] = []
    for s in sections_raw:
        sec = _parse_section(s)
        sections.append({
            "code": sec.code,
            "code_display": sec.code_display,
            "code_system": sec.code_system,
            "code_system_name": sec.code_system_name,
            "title": sec.title,
            "text": sec.text,
            "entries": sec.entries,
        })

    # 向后兼容：保留旧的顶层字段
    parsed: Dict[str, Any] = {
        "title": meta.get("title"),
        "doc_type": meta.get("doc_type"),
        "effective_time": meta.get("effective_time"),
        "patient_id": patient.get("inpatient_no") or patient.get("outpatient_no"),
        "sections": sections,

        # 新增字段（additive）
        "meta": meta,
        "patient": patient,
        "encounter": encounter,
        "authors": authors,
        "authenticators": authenticators,
        "informant": informant,
        "custodian": custodian,
        "requesting_facility": requesting_facility,
    }

    doc_id = _build_doc_id(root, source_path, content)

    logger.info(
        "hl7_xml_parser.parsed",
        extra={
            "doc_id": doc_id,
            "doc_type": meta.get("doc_type"),
            "title": meta.get("title"),
            "n_sections": len(sections),
            "n_entries": sum(len(s["entries"]) for s in sections),
            "patient_inpatient_no": patient.get("inpatient_no"),
            "encounter_dept": encounter.get("department"),
            "effective_time": meta.get("effective_time"),
            "source_path": source_path,
        },
    )
    return RawXmlDocument(
        doc_id=doc_id,
        doc_type=meta.get("doc_type") or "unknown",
        parsed=parsed,
        source_path=source_path if source_path != "<bytes>" else None,
    )


def _build_doc_id(
    root: etree._Element,
    source_path: str,
    content: bytes,
) -> str:
    """优先使用 CDA <id root/@extension>；缺失则以内容 hash 兜底。"""

    id_node = _find(root, "./id")
    if id_node is not None:
        ext = id_node.get("extension")
        if ext:
            return f"doc:{ext}"
        root_oid = id_node.get("root")
        if root_oid:
            return f"doc:{root_oid}"
    digest = hashlib.sha1(content).hexdigest()[:16]
    return f"doc:sha1_{digest}"


# ---------------------------------------------------------------------------
# 医生视角原文渲染（2026-07-17 新增）
# ---------------------------------------------------------------------------
# 从 :func:`parse_bytes` / :func:`parse_file` 得到的 RawXmlDocument 渲染成
# 一段医生阅读友好的中文文本。相比旧的 :func:`extract_cda_text`（简化 XML
# 遍历，只抽 code.displayName 作 name → 化验项全变"检验定量结果:value"），
# 这里走 **完整解析后的 parsed 结构**，含中国 CDA 的 CLUSTER organizer
# 展平（item_code / value / unit / specimen 三级配对），BATTERY 复合值、
# procedure、related 子 observation 递归。
#
# 用途：前端"点击文件行查看原文"（build_source_view kind=text）。
# ---------------------------------------------------------------------------

_LONG_TEXT_MAX_CHARS = 4000   # 单条 value 上限；超长 CDATA 截断避免炸出巨长段落
_SECTION_INDENT = "  "        # section 内每行缩进


def render_document_text(doc: RawXmlDocument, *, max_chars: int = 80000) -> str:
    """把一份 RawXmlDocument 渲染成医生视角原文（含 CLUSTER 化验项展平）。

    格式：
        ─── 【文档标题】 doc_id=xxx ───
        ## 章节标题 1
          entry line
          · lab_item = value unit (specimen)
          ...
        ## 章节标题 2
          ...
    """

    lines: List[str] = []
    parsed = doc.parsed if isinstance(doc.parsed, dict) else {}
    title = parsed.get("title") or parsed.get("doc_type") or "unknown"
    header = f"─── 【{title}】 doc_id={doc.doc_id} ───"
    lines.append(header)

    # 头部：如有 patient / encounter 元数据也带上（简化摘要）
    patient = parsed.get("patient") or {}
    encounter = parsed.get("encounter") or {}
    demo_bits: List[str] = []
    if patient.get("name"):
        demo_bits.append(f"姓名: {patient['name']}")
    if patient.get("gender"):
        demo_bits.append(str(patient["gender"]))
    if isinstance(patient.get("age"), dict) and patient["age"].get("value"):
        demo_bits.append(f"{patient['age']['value']}岁")
    elif patient.get("age"):
        demo_bits.append(f"{patient['age']}岁")
    if encounter.get("department"):
        demo_bits.append(f"科室: {encounter['department']}")
    if encounter.get("admission_time"):
        demo_bits.append(f"入院: {encounter['admission_time']}")
    if demo_bits:
        lines.append("患者信息: " + "  ".join(demo_bits))

    for sec in parsed.get("sections") or []:
        section_block = _render_section_public(sec)
        if section_block:
            lines.append(section_block)

    out = "\n".join(lines)
    if len(out) > max_chars:
        out = out[:max_chars] + "\n\n… [已截断，超 " + str(max_chars) + " 字符]"
    return out


def _render_section_public(sec: Dict[str, Any]) -> str:
    """渲染单个 section：识别化验型（含 CLUSTER organizer）走化验专用格式。"""

    entries = sec.get("entries") or []
    sec_text = sec.get("text") or ""
    if not entries and not sec_text:
        return ""

    title = sec.get("title") or sec.get("code_display") or sec.get("code") or "(章节)"

    # 化验章节判定：STUDIES SUMMARY 段落 + 含 CLUSTER organizer
    is_lab_section = (
        (sec.get("code_display") or "") == "STUDIES SUMMARY"
        and any(
            (e.get("kind") == "organizer" and e.get("class_code") == "CLUSTER")
            for e in entries
        )
    )

    if is_lab_section:
        content_lines = _render_lab_section_public(entries)
    else:
        content_lines = _render_generic_section_public(entries, sec_text)

    real_lines = [ln for ln in content_lines if ln and ln.strip()]
    if not real_lines:
        return ""
    return f"## {title}\n" + "\n".join(_SECTION_INDENT + ln for ln in real_lines)


def _render_lab_section_public(entries: List[Dict[str, Any]]) -> List[str]:
    """化验型 section：method/category 头 + CLUSTER 展平列表 + 其他 observation。"""

    lines: List[str] = []
    method: Optional[str] = None
    category: Optional[str] = None
    labs: List[Dict[str, Any]] = []
    other_obs_lines: List[str] = []

    for e in entries:
        kind = e.get("kind")
        if kind == "observation":
            cd = e.get("code_display") or ""
            if cd == "检验方法名称":
                method = e.get("value")
            elif cd == "检验类别":
                category = e.get("value")
            else:
                rendered = _render_entry_public(e)
                if rendered:
                    other_obs_lines.append(rendered)
        elif kind == "organizer" and e.get("class_code") == "CLUSTER":
            labs.append(e.get("flattened") or {})

    if method:
        header = f"检验方法: {method}"
        if category and category not in ("无", None, ""):
            header += f" ({category})"
        lines.append(header)

    if labs:
        lines.append("化验结果:")
        for f in labs:
            item = f.get("item_code") or f.get("item_code_id") or "?"
            val = f.get("value") if f.get("value") is not None else "?"
            unit = f.get("unit") or ""
            specimen = f.get("specimen") or ""
            ref = f.get("reference_range") or f.get("ref_range") or ""
            extras = []
            if specimen:
                extras.append(specimen)
            if ref:
                extras.append(f"参考 {ref}")
            extra_str = f" ({', '.join(extras)})" if extras else ""
            lines.append(f"  · {item} = {val}{' ' + unit if unit else ''}{extra_str}")

    lines.extend(other_obs_lines)
    return lines


def _render_generic_section_public(entries: List[Dict[str, Any]], sec_text: str) -> List[str]:
    lines: List[str] = []
    for e in entries:
        rendered = _render_entry_public(e)
        if rendered:
            lines.append(rendered)
    if sec_text:
        lines.append(sec_text.strip())
    return lines


def _render_entry_public(entry: Dict[str, Any], indent: int = 0) -> str:
    """把一条 entry 渲染成 1~N 行中文（复用 specialist_agent 里的逻辑）。"""

    kind = entry.get("kind")
    prefix = "  " * indent

    if kind == "observation":
        display = entry.get("code_display") or entry.get("code") or "?"
        val = entry.get("value")
        unit = entry.get("unit") or ""
        vtype = entry.get("value_type")

        if vtype == "BL":
            val_str = "是" if val is True else ("否" if val is False else "?")
        elif vtype == "CD":
            cd_disp = entry.get("cd_display") or ""
            val_str = str(val or "")
            if cd_disp and cd_disp not in ("z", ""):
                val_str = f"{val_str} ({cd_disp})".strip()
        elif val is None:
            val_str = ""
        else:
            val_str = str(val)

        if len(val_str) > _LONG_TEXT_MAX_CHARS:
            val_str = val_str[:_LONG_TEXT_MAX_CHARS] + " ... [略]"

        base = f"{prefix}{display}: {val_str}{' ' + unit if unit else ''}".rstrip(": ")
        if val_str.strip() in ("", "无", "-", "未记录"):
            return ""

        related = entry.get("related") or []
        sub_lines = [_render_entry_public(r, indent + 1) for r in related]
        sub_lines = [s for s in sub_lines if s]
        if sub_lines:
            return base + "\n" + "\n".join(sub_lines)
        return base

    if kind == "organizer":
        cc = entry.get("class_code") or ""
        if cc == "BATTERY":
            cardinal = entry.get("cardinal_value")
            display = entry.get("code_display") or "复合值"
            if cardinal:
                return f"{prefix}{display}: {cardinal}"
            named = entry.get("named_values") or {}
            if named:
                return f"{prefix}{display}: " + ", ".join(f"{k}={v}" for k, v in named.items())
            return ""
        if cc == "CLUSTER":
            f = entry.get("flattened") or {}
            item = f.get("item_code") or f.get("item_code_id") or "?"
            val = f.get("value") or "?"
            unit = f.get("unit") or ""
            specimen = f.get("specimen") or ""
            return f"{prefix}{item} = {val}{' ' + unit if unit else ''}" + (f" ({specimen})" if specimen else "")
        comps = entry.get("components") or []
        sub = [_render_entry_public(c, indent + 1) for c in comps]
        sub = [s for s in sub if s]
        return "\n".join(sub)

    if kind == "procedure":
        display = entry.get("code_display") or entry.get("code") or "手术"
        eff = entry.get("effective_time") or ""
        target = entry.get("target_site_display") or ""
        header = f"{prefix}手术: {display}"
        if target and target != "-":
            header += f" (部位: {target})"
        if eff:
            header += f" @ {eff}"
        related = entry.get("related") or []
        sub = [_render_entry_public(r, indent + 1) for r in related]
        sub = [s for s in sub if s]
        if sub:
            return header + "\n" + "\n".join(sub)
        return header

    return ""


__all__ = ["parse_file", "parse_bytes", "parse_directory", "render_document_text"]
