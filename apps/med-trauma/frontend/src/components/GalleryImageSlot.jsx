import { memo } from 'react';
import { LINE, S } from '../warTrauma/themeStyles';
import { ZoomableImage } from './ImageLightbox';

function GalleryImageSlot({
  modality,
  item,
  result,
  compact,
  onOpenUpload,
  onClear,
  /** 多图时指定当前槽位预览（默认用 item.preview） */
  previewSrc: previewSrcProp,
  /** 多图时的序号文案，如 "1/4" */
  sliceLabel,
  imageIndex = 0,
  itemStyle,
  boxStyle,
  /** 多图清除时用；有值则 × 只清整个模态（仍走 onClear(modality.key)） */
}) {
  const done = result && result.status === 'done';
  const analyzing = result && result.status === 'streaming';
  const isMock = !!item.isMock && !item.file;
  const previewSrc = previewSrcProp || item.preview;
  const fileName = item.files?.[imageIndex]?.name
    || (imageIndex === 0 ? item.file?.name : '')
    || item.mockName
    || '';
  // 一律「影像 N」，不展示创面/心电图等模态类型标签
  const label = sliceLabel ? `影像 ${sliceLabel}` : '影像';

  return (
    <div style={{ ...S.galleryItem, ...(compact ? S.galleryItemCompact : S.galleryItemFixed), ...itemStyle }}>
      <div
        style={{
          ...S.galleryBox,
          ...(compact ? S.galleryBoxCompact : S.galleryBoxFixed),
          border: `1px solid ${LINE}`,
          ...(done ? S.uploadBoxDone : {}),
          ...(analyzing ? S.uploadBoxActive : {}),
          ...boxStyle,
        }}
      >
        <ZoomableImage src={previewSrc} alt={label} style={S.uploadImg} />
        {sliceLabel && !done && !analyzing && (
          <span style={S.sliceTag}>{`影像 ${sliceLabel}`}</span>
        )}
        {!analyzing && (
          <span
            className="wt-hit wt-hit--chip"
            style={S.replaceBtn}
            title="替换为本地图片"
            onClick={(e) => { e.stopPropagation(); onOpenUpload(modality.key, imageIndex); }}
          >换</span>
        )}
        {!analyzing && (
          <span
            className="wt-hit wt-hit--chip"
            style={S.removeBtn}
            title="移除该影像（重新分析时不再使用）"
            onClick={(e) => { e.stopPropagation(); onClear(modality.key, imageIndex); }}
          >×</span>
        )}
        {analyzing && <div style={S.uploadBadgeRun}>解析中</div>}
      </div>
      <div style={{ ...S.galleryLabel, ...(compact ? S.galleryLabelCompact : {}) }}>{label}</div>
      {done ? (
        <div style={{ ...S.galleryMeta, ...(compact ? S.galleryMetaCompact : {}) }}>
          <span style={S.parseOk}>解析完成</span>
          <span style={S.findBadge}>{result.findings} 项</span>
        </div>
      ) : analyzing ? (
        <div style={S.galleryMeta}><span style={S.parseRun}>正在分析</span></div>
      ) : (
        <div style={{ ...S.galleryMeta, ...(compact ? S.galleryMetaCompact : {}) }} title={fileName}>
          {isMock ? '' : (fileName || '已上传')}
        </div>
      )}
    </div>
  );
}

export default memo(GalleryImageSlot);
