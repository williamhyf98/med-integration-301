"""Translate 5 eval cases to Chinese, call G9-V-Med-0320, evaluate."""
import json, os, requests, re, time

for k in ("http_proxy","https_proxy","all_proxy","HTTP_PROXY","HTTPS_PROXY","ALL_PROXY"):
    os.environ.pop(k, None)

API = "http://127.0.0.1:8000"
MODEL = "G9-V-Med-0320"

CASES = [
    {
        "id": 1,
        "domain": "放射医学 / X射线物理",
        "question": (
            "研究骨折时需要使用硬X射线，其最短波长为 $10^{-11}$ m。"
            "X射线管中电子的加速电压应为多少？\n"
            "选项：\n"
            "A. < 144.2 kV\n"
            "B. < 124.2 kV\n"
            "C. < 114.2 kV\n"
            "D. 60 kV 到 70 kV 之间\n"
            "E. > 124.2 kV\n"
            "F. < 134.2 kV\n"
            "G. = 100 kV\n"
            "H. > 154.2 kV\n"
            "I. > 134.2 kV\n"
            "请直接给出正确选项的字母。"
        ),
        "correct": "B",
    },
    {
        "id": 2,
        "domain": "骨科 / 膝关节置换术",
        "question": (
            "在后交叉韧带牺牲型全膝关节置换术的试模阶段，术者发现屈曲间隙与伸展间隙之间"
            "存在显著不平衡——屈曲位明显不稳定，而伸展间隙平衡良好。"
            "以下哪项术中调整最合适？\n"
            "选项：\n"
            "A. 增大股骨假体尺寸并加用后方垫块\n"
            "B. 额外截除远端股骨\n"
            "C. 进一步松解后关节囊\n"
            "D. 增大股骨假体外旋角度\n"
            "E. 增大胫骨假体尺寸\n"
            "F. 缩小股骨假体尺寸\n"
            "G. 进一步截除股骨后髁\n"
            "H. 改为限制型髁间假体\n"
            "I. 进一步松解内侧软组织\n"
            "J. 减小胫骨后倾角\n"
            "请直接给出正确选项的字母。"
        ),
        "correct": "A",
    },
    {
        "id": 3,
        "domain": "重症感染 / 尿路病原学",
        "question": (
            "一名56岁男性因发热正在ICU监护，此前因严重呼吸道感染住院两周。"
            "今晨护士发现其导尿管中出现浑浊尿液，尿培养显示革兰阳性球菌。"
            "血琼脂培养结果（假设图片显示典型菌落）。"
            "以下哪项特征最可能与该致病菌相关？\n"
            "选项：\n"
            "A. 对光敏素（Optochin）敏感\n"
            "B. 溶血素分泌\n"
            "C. 胆汁不溶\n"
            "D. 七叶苷水解\n"
            "E. 马尿酸水解\n"
            "请直接给出正确选项的字母。"
        ),
        "correct": "D",
    },
    {
        "id": 4,
        "domain": "神经影像 / 颅脑CT病灶定位",
        "question": (
            "一名患者的颅脑CT显示有一个新发病灶。"
            "以下哪个位置是该新病灶最可能的所在？\n"
            "选项：\n"
            "A. 右侧颞区\n"
            "B. 左侧额区\n"
            "C. 左侧顶区\n"
            "D. 右侧顶区\n"
            "请直接给出正确选项的字母。"
        ),
        "correct": "A",
    },
    {
        "id": 5,
        "domain": "遗传病理 / 核型分析",
        "question": (
            "某患者的核型分析结果显示染色体总数为69条（三倍体），性染色体为XXY。"
            "该核型最符合以下哪种疾病？\n"
            "选项：\n"
            "A. 部分性葡萄胎\n"
            "B. 完全性葡萄胎\n"
            "C. XX男性综合征\n"
            "D. Turner综合征\n"
            "E. 超雌综合征（47,XXX）\n"
            "请直接给出正确选项的字母。"
        ),
        "correct": "A",
    },
]

results = []
for c in CASES:
    print(f"\n{'='*60}")
    print(f"Case {c['id']}: {c['domain']}")
    print(f"正确答案: {c['correct']}")
    print(f"{'='*60}")

    sid = f"test-cn-case-{c['id']}-{int(time.time())}"
    try:
        resp = requests.post(
            f"{API}/chat",
            data={
                "prompt": c["question"],
                "session_id": sid,
                "model": MODEL,
                "stream": "false",
                "max_tokens": "2048",
                "enable_think": "false",
                "use_system_prompt": "true",
                "temperature": "0.3",
                "top_p": "0.8",
            },
            timeout=120,
        )
        resp.raise_for_status()
        answer_text = resp.json().get("response", "")
    except Exception as e:
        answer_text = f"[ERROR] {e}"

    answer_letter = ""
    for m in re.finditer(r'\b([A-J])\b', answer_text[:200]):
        answer_letter = m.group(1)
        break
    if not answer_letter:
        last_line = answer_text.strip().split('\n')[-1].strip()
        m2 = re.search(r'([A-J])', last_line)
        if m2:
            answer_letter = m2.group(1)

    is_correct = answer_letter == c["correct"]
    status = "CORRECT" if is_correct else "WRONG"

    print(f"模型回答（前300字）: {answer_text[:300]}")
    print(f"提取答案: {answer_letter}  | 正确答案: {c['correct']}  | {status}")

    results.append({
        "id": c["id"],
        "domain": c["domain"],
        "correct_answer": c["correct"],
        "model_answer": answer_letter,
        "is_correct": is_correct,
        "full_response": answer_text,
        "question": c["question"],
    })

    # cleanup test session
    try:
        import sqlite3
        _db = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend", "chat_history.db")
        conn = sqlite3.connect(_db)
        conn.execute("DELETE FROM messages WHERE session_id=?", (sid,))
        conn.execute("DELETE FROM sessions WHERE id=?", (sid,))
        conn.commit()
        conn.close()
    except:
        pass

print("\n" + "="*60)
print("汇总:")
print("="*60)
for r in results:
    tag = "✓" if r["is_correct"] else "✗"
    print(f"  {tag} Case {r['id']} [{r['domain']}]: 模型={r['model_answer']}  正确={r['correct_answer']}")

correct_count = sum(1 for r in results if r["is_correct"])
print(f"\n正确率: {correct_count}/{len(results)}")

with open("test_cn_results.json", "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=2)
print("\n结果已保存到 test_cn_results.json")
