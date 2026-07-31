import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  ConfigProvider,
  Descriptions,
  Divider,
  Drawer,
  Input,
  InputNumber,
  Popover,
  Select,
  Space,
  Spin,
  Switch,
  Tabs,
  Tag,
  Typography,
  message,
  theme as antdTheme,
} from 'antd';
import {
  QuestionCircleOutlined,
  ReloadOutlined,
  SaveOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import axios from 'axios';
import AttachmentCacheManager from './AttachmentCacheManager.jsx';
import ModelConfigManager from './ModelConfigManager.jsx';

const { Paragraph, Text, Title } = Typography;
const { TextArea } = Input;

const INGESTION_LIMIT_HELP = {
  'file-size': '单文件大小（max_file_bytes）：单个附件不能超过这个大小。例：一个 70MB DICOM 会被拒。',
  'file-count': '单批文件数（max_files）：一次上传（一个 batch）最多多少个文件。例：拖进文件夹里有 80 个文件会报超限。',
  'batch-size': '单批总大小（max_batch_bytes）：这一批所有文件加起来的总字节上限。例：40 个各 8MB 的文件合计 320MB，即使个数没超也会拒。',
  'batch-count': '单次聊天批次数（max_chat_batches）：一次聊天请求最多引用多少个已解析的附件批次。例：你连续上传了 20 批资料，发送时最多带上其中 16 批。',
  depth: '目录最大深度（max_depth）：上传文件夹时，相对路径最多嵌套几层。例：a/b/c/... 超过 8 层会报目录过深。',
  'text-summary': '单文件文本摘要（max_text_chars）：PDF/文本/CDA 等解析后，写入摘要的单文件文本上限。例：长 PDF 只截前约 6000 字进摘要。',
  'chat-summary': '聊天注入摘要（max_chat_summary_chars）：真正塞进模型 prompt 的附件文字摘要总长度上限。例：多份报告拼起来超过 12000 字会被截断。',
};

function limitLabelWithHelp(title, helpText) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
      <span>{title}</span>
      <Popover
        trigger="click"
        placement="topLeft"
        content={<div style={{ maxWidth: 360, lineHeight: 1.6 }}>{helpText}</div>}
      >
        <QuestionCircleOutlined
          role="button"
          tabIndex={0}
          aria-label={`${title}说明`}
          style={{ opacity: 0.55, cursor: 'pointer', fontSize: 13 }}
        />
      </Popover>
    </span>
  );
}

const PARAMETER_FIELDS = [
  { key: 'temperature', label: 'Temperature', min: 0, max: 2, step: 0.05 },
  { key: 'topP', label: 'Top P', min: 0, max: 1, step: 0.05 },
  { key: 'topK', label: 'Top K', min: 1, max: 100, step: 1 },
  { key: 'minP', label: 'Min P', min: 0, max: 1, step: 0.01 },
  { key: 'presencePenalty', label: 'Presence Penalty', min: 0, max: 2, step: 0.1 },
  { key: 'frequencyPenalty', label: 'Frequency Penalty', min: 0, max: 2, step: 0.1 },
  { key: 'repetitionPenalty', label: 'Repetition Penalty', min: 1, max: 2, step: 0.05 },
  { key: 'maxTokens', label: 'Max Tokens', min: 64, max: 131072, step: 1024 },
];

const sectionStyle = {
  padding: 16,
  border: '1px solid var(--t08)',
  borderRadius: 12,
  background: 'var(--t-card)',
};

const fieldGridStyle = {
  display: 'grid',
  gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))',
  gap: 14,
};

function getErrorText(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (error?.message) return error.message;
  return fallback;
}

function formatBytes(value) {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes >= 1024 ** 3) return `${(bytes / (1024 ** 3)).toFixed(1)} GiB`;
  if (bytes >= 1024 ** 2) return `${(bytes / (1024 ** 2)).toFixed(1)} MiB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${bytes} B`;
}

function SystemConfigDrawer({
  apiBase,
  open,
  onClose,
  themeMode = 'light',
  models = [],
  onModelsChanged,
  selectedModel,
  modelLoading,
  onModelSelect,
  samplingParams,
  onSamplingChange,
  onRestoreDefaults,
  enableThink,
  onEnableThinkChange,
  enableRag = false,
  onEnableRagChange,
  useSystemPrompt,
  onUseSystemPromptChange,
  taskModes = [],
  taskMode,
  onTaskModeChange,
  systemPromptText,
  onSystemPromptTextChange,
  onSaveSystemPrompt,
}) {
  const [runtimeConfig, setRuntimeConfig] = useState(null);
  const [runtimeDraft, setRuntimeDraft] = useState({
    max_dicom_frames_per_file: null,
    max_dicom_model_images: null,
    max_image_long_side: null,
  });
  const [runtimeLoading, setRuntimeLoading] = useState(false);
  const [runtimeSaving, setRuntimeSaving] = useState(false);
  const [runtimeError, setRuntimeError] = useState('');
  const [modelStatus, setModelStatus] = useState(null);
  const [modelStatusError, setModelStatusError] = useState('');
  const [promptSaving, setPromptSaving] = useState(false);
  const [activeTab, setActiveTab] = useState('model');

  const displayedModel = models.some((model) => model.name === selectedModel)
    ? selectedModel
    : models[0]?.name;
  const selectedModelInfo = useMemo(
    () => models.find((item) => item.name === displayedModel) || null,
    [displayedModel, models],
  );

  const providerTheme = useMemo(() => {
    const usesDarkAlgorithm = themeMode === 'dark' || themeMode === 'field';
    const isFieldTheme = themeMode === 'field';
    const colorPrimary = themeMode === 'dark'
      ? '#4db0ff'
      : isFieldTheme
        ? '#b5ad7b'
        : '#496b52';
    return {
      algorithm: usesDarkAlgorithm ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
      token: {
        colorPrimary,
        ...(isFieldTheme ? {
          colorBgBase: '#52604a',
          colorBgContainer: '#68755f',
          colorBgElevated: '#616f59',
          colorBgLayout: '#52604a',
          colorBgSpotlight: '#4c5945',
          colorFill: '#65725c',
          colorFillSecondary: '#616e58',
          colorFillTertiary: '#5d6a54',
          colorFillQuaternary: '#596650',
          colorFillAlter: '#5e6b56',
          colorBorder: '#958c6e',
          colorBorderSecondary: '#817961',
          colorText: '#f2eddf',
          colorTextSecondary: '#e0dac7',
          colorTextTertiary: '#c9c1a7',
          colorTextQuaternary: '#b7af96',
          colorTextPlaceholder: '#c9c1a7',
          colorLink: '#e0d6aa',
          colorLinkHover: '#eee5c3',
          colorLinkActive: '#bdb382',
          colorInfo: '#b9af7c',
          colorInfoBg: '#5f6c56',
          colorInfoBorder: '#91886b',
          colorSuccess: '#cbd59d',
          colorSuccessBg: '#65725c',
          colorSuccessBorder: '#9ba47a',
          colorWarning: '#d8c68c',
          colorWarningBg: '#6b7057',
          colorWarningBorder: '#a89c70',
          colorError: '#e2b4a1',
          colorErrorBg: '#705d51',
          colorErrorBorder: '#ae8877',
          colorPrimaryBg: '#66735d',
          colorPrimaryBgHover: '#6c7963',
          controlOutline: 'rgba(181, 173, 123, 0.22)',
        } : {}),
        borderRadius: 10,
      },
      components: isFieldTheme ? {
        Drawer: {
          colorBgElevated: '#52604a',
        },
        Input: {
          colorBgContainer: '#66745e',
          colorBorder: '#8d8468',
          activeBorderColor: '#a79d78',
          hoverBorderColor: '#9b9272',
        },
        InputNumber: {
          colorBgContainer: '#66745e',
          colorBorder: '#8d8468',
          activeBorderColor: '#a79d78',
          hoverBorderColor: '#9b9272',
        },
        Select: {
          colorBgContainer: '#66745e',
          colorBorder: '#8d8468',
          activeBorderColor: '#a79d78',
          hoverBorderColor: '#9b9272',
        },
        Table: {
          colorBgContainer: '#68755f',
          headerBg: '#5e6b56',
          headerColor: '#eee8d8',
          rowHoverBg: '#707d67',
          borderColor: '#817961',
        },
        Descriptions: {
          labelBg: '#5e6b56',
          contentColor: '#f2eddf',
          labelColor: '#e0dac7',
        },
        Alert: {
          colorInfoBg: '#5f6c56',
          colorInfoBorder: '#91886b',
        },
        Tag: {
          defaultBg: '#69765f',
          defaultColor: '#eee8d8',
        },
        Collapse: {
          headerBg: '#5e6b56',
          contentBg: '#68755f',
        },
        Tabs: {
          itemColor: '#d9d3c0',
          itemHoverColor: '#ece3c9',
          itemSelectedColor: '#f0e6c5',
          inkBarColor: '#b5ad7b',
        },
      } : undefined,
    };
  }, [themeMode]);

  const fetchRuntimeConfig = useCallback(async () => {
    setRuntimeLoading(true);
    setRuntimeError('');
    try {
      const response = await axios.get(`${apiBase}/runtime-config`);
      const attachments = response.data?.attachments;
      if (!attachments) throw new Error('后端未返回 attachments 配置');
      setRuntimeConfig(response.data);
      setRuntimeDraft({
        max_dicom_frames_per_file: attachments.max_dicom_frames_per_file,
        max_dicom_model_images: attachments.max_dicom_model_images,
        max_image_long_side: attachments.max_image_long_side,
      });
    } catch (error) {
      setRuntimeConfig(null);
      setRuntimeError(getErrorText(error, '运行时配置加载失败'));
    } finally {
      setRuntimeLoading(false);
    }
  }, [apiBase]);

  const fetchModelStatus = useCallback(async () => {
    setModelStatusError('');
    try {
      const response = await axios.get(`${apiBase}/vllm/status`);
      setModelStatus(response.data);
    } catch (error) {
      setModelStatus(null);
      setModelStatusError(getErrorText(error, '模型状态暂不可用'));
    }
  }, [apiBase]);

  useEffect(() => {
    if (!open) return;
    fetchRuntimeConfig();
  }, [fetchRuntimeConfig, open]);

  useEffect(() => {
    if (!open) return;
    fetchModelStatus();
  }, [fetchModelStatus, modelLoading, open, selectedModel]);

  const loadedModel = (modelStatus?.loaded_models || []).find(
    (item) => item.model === displayedModel,
  );
  const isCurrentModel = modelStatus?.current_model === displayedModel;
  const supportsThink = Boolean(selectedModelInfo?.supports_think);
  const selectedModelId = selectedModelInfo?.model_id || selectedModelInfo?.path || '';
  const loadState = modelLoading
    ? { color: 'processing', text: '加载中' }
    : ((loadedModel?.ready || isCurrentModel)
      ? { color: 'success', text: '已就绪' }
      : { color: 'default', text: modelStatus ? '未加载' : '状态未知' });

  const handleModelChange = async (modelName) => {
    try {
      await onModelSelect(modelName);
    } finally {
      await fetchModelStatus();
    }
  };

  const runtimeDraftValid = Number.isInteger(runtimeDraft.max_dicom_frames_per_file)
    && runtimeDraft.max_dicom_frames_per_file >= 1
    && runtimeDraft.max_dicom_frames_per_file <= 64
    && Number.isInteger(runtimeDraft.max_dicom_model_images)
    && runtimeDraft.max_dicom_model_images >= 1
    && runtimeDraft.max_dicom_model_images <= 256
    && Number.isInteger(runtimeDraft.max_image_long_side)
    && runtimeDraft.max_image_long_side >= 256
    && runtimeDraft.max_image_long_side <= 4096;

  const saveRuntimeConfig = async () => {
    if (!runtimeDraftValid) return;
    setRuntimeSaving(true);
    setRuntimeError('');
    try {
      const response = await axios.put(`${apiBase}/runtime-config`, {
        attachments: {
          max_dicom_frames_per_file: runtimeDraft.max_dicom_frames_per_file,
          max_dicom_model_images: runtimeDraft.max_dicom_model_images,
          max_image_long_side: runtimeDraft.max_image_long_side,
        },
      });
      setRuntimeConfig(response.data);
      const attachments = response.data?.attachments || {};
      setRuntimeDraft({
        max_dicom_frames_per_file: attachments.max_dicom_frames_per_file,
        max_dicom_model_images: attachments.max_dicom_model_images,
        max_image_long_side: attachments.max_image_long_side,
      });
      message.success('图像与 DICOM 运行时配置已保存');
    } catch (error) {
      const text = getErrorText(error, '运行时配置保存失败');
      setRuntimeError(text);
      message.error(text);
    } finally {
      setRuntimeSaving(false);
    }
  };

  const saveTaskPrompt = async () => {
    setPromptSaving(true);
    try {
      await onSaveSystemPrompt();
    } finally {
      setPromptSaving(false);
    }
  };

  const attachmentConfig = runtimeConfig?.attachments || {};
  const limits = attachmentConfig.limits || attachmentConfig;
  const limitItems = [
    {
      key: 'file-size',
      label: limitLabelWithHelp('单文件大小', INGESTION_LIMIT_HELP['file-size']),
      children: formatBytes(limits.max_file_bytes),
    },
    {
      key: 'file-count',
      label: limitLabelWithHelp('单批文件数', INGESTION_LIMIT_HELP['file-count']),
      children: limits.max_files ?? '—',
    },
    {
      key: 'batch-size',
      label: limitLabelWithHelp('单批总大小', INGESTION_LIMIT_HELP['batch-size']),
      children: formatBytes(limits.max_batch_bytes),
    },
    {
      key: 'batch-count',
      label: limitLabelWithHelp('单次聊天批次数', INGESTION_LIMIT_HELP['batch-count']),
      children: limits.max_chat_batches ?? '—',
    },
    {
      key: 'depth',
      label: limitLabelWithHelp('目录最大深度', INGESTION_LIMIT_HELP.depth),
      children: limits.max_depth ?? '—',
    },
    {
      key: 'text-summary',
      label: limitLabelWithHelp('单文件文本摘要', INGESTION_LIMIT_HELP['text-summary']),
      children: limits.max_text_chars == null ? '—' : `${limits.max_text_chars} 字符`,
    },
    {
      key: 'chat-summary',
      label: limitLabelWithHelp('聊天注入摘要', INGESTION_LIMIT_HELP['chat-summary']),
      children: limits.max_chat_summary_chars == null ? '—' : `${limits.max_chat_summary_chars} 字符`,
    },
  ];

  const modelTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div style={sectionStyle}>
        <Title level={5} style={{ marginTop: 0 }}>当前聊天模型</Title>
        <Select
          value={displayedModel}
          onChange={handleModelChange}
          disabled={modelLoading || models.length === 0}
          style={{ width: '100%' }}
          placeholder="选择模型"
          options={models.map((model) => ({
            value: model.name,
            label: model.display_name,
          }))}
        />
        <Paragraph type="secondary" style={{ margin: '8px 0 0' }}>
          聊天栏模型列表与下方“模型 API 配置”保持一致；新增、修改或删除后自动刷新。
        </Paragraph>
        <Divider style={{ margin: '16px 0' }} />
        <Descriptions
          size="small"
          column={1}
          items={[
            {
              key: 'display-name',
              label: '显示名',
              children: selectedModelInfo?.display_name || '—',
            },
            {
              key: 'model-id',
              label: '模型 ID',
              children: <Text copyable={Boolean(selectedModelId)}>{selectedModelId || '—'}</Text>,
            },
            {
              key: 'think',
              label: 'Think',
              children: supportsThink
                ? <Tag color="blue">支持</Tag>
                : <Tag>不支持</Tag>,
            },
            {
              key: 'load-state',
              label: '加载状态',
              children: (
                <Space size={6}>
                  <Tag color={loadState.color}>{loadState.text}</Tag>
                  {loadedModel?.gpus?.length > 0 && (
                    <Text type="secondary">GPU {loadedModel.gpus.join(', ')}</Text>
                  )}
                </Space>
              ),
            },
          ]}
        />
      </div>
      <ModelConfigManager
        apiBase={apiBase}
        active={open}
        onModelsChanged={onModelsChanged}
      />
      {modelStatusError && (
        <Alert
          type="warning"
          showIcon
          message="模型加载状态暂不可用"
          description={modelStatusError}
        />
      )}
      <Paragraph type="secondary" style={{ marginBottom: 0 }}>
        切换模型会预加载目标模型、关闭 Think，并恢复该模型的默认推理参数。
      </Paragraph>
    </Space>
  );

  const inferenceTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div style={sectionStyle}>
        <Space align="center" style={{ width: '100%', justifyContent: 'space-between', marginBottom: 14 }}>
          <Title level={5} style={{ margin: 0 }}>采样与输出</Title>
          <Button icon={<ReloadOutlined />} onClick={onRestoreDefaults}>
            恢复当前模型默认参数
          </Button>
        </Space>
        <div style={fieldGridStyle}>
          {PARAMETER_FIELDS.map((field) => (
            <label key={field.key}>
              <Text style={{ display: 'block', marginBottom: 6 }}>{field.label}</Text>
              <InputNumber
                value={samplingParams[field.key]}
                min={field.min}
                max={field.max}
                step={field.step}
                precision={field.step < 1 ? Math.max(0, String(field.step).split('.')[1]?.length || 0) : 0}
                onChange={(value) => {
                  if (value != null) onSamplingChange(field.key, value);
                }}
                style={{ width: '100%' }}
              />
            </label>
          ))}
        </div>
      </div>
      <div style={sectionStyle}>
        <Title level={5} style={{ marginTop: 0 }}>行为开关</Title>
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <div>
              <Text strong>Think 模式</Text>
              <div><Text type="secondary">切换时自动套用对应的模型参数预设</Text></div>
            </div>
            <Switch
              checked={supportsThink && enableThink}
              disabled={!supportsThink}
              onChange={onEnableThinkChange}
            />
          </Space>
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <div>
              <Text strong>RAG 模式</Text>
              <div><Text type="secondary">开启后对话会检索战创伤教材并注入证据</Text></div>
            </div>
            <Switch
              checked={!!enableRag}
              onChange={onEnableRagChange}
            />
          </Space>
          <Space style={{ width: '100%', justifyContent: 'space-between' }}>
            <div>
              <Text strong>启用 System Prompt</Text>
              <div><Text type="secondary">关闭后当前聊天请求不注入任务 Prompt</Text></div>
            </div>
            <Switch checked={useSystemPrompt} onChange={onUseSystemPromptChange} />
          </Space>
        </Space>
      </div>
    </Space>
  );

  const dicomTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      {runtimeLoading && (
        <div style={{ padding: 40, textAlign: 'center' }}>
          <Spin tip="正在加载运行时配置..." />
        </div>
      )}
      {!runtimeLoading && runtimeError && (
        <Alert
          type="error"
          showIcon
          message="运行时配置不可用"
          description={runtimeError}
          action={<Button size="small" onClick={fetchRuntimeConfig}>重试</Button>}
        />
      )}
      {!runtimeLoading && runtimeConfig && (
        <>
          <div style={sectionStyle}>
            <Title level={5} style={{ marginTop: 0 }}>图像与 DICOM 预算</Title>
            <Paragraph type="secondary" style={{ marginTop: 0 }}>
              用于控制多源附件注入模型时的图像压力。数值越小越省上下文，但可见帧数/清晰度也会降低。
            </Paragraph>
            <div style={fieldGridStyle}>
              <label>
                <Text style={{ display: 'block', marginBottom: 6 }}>每文件最大帧数</Text>
                <InputNumber
                  value={runtimeDraft.max_dicom_frames_per_file}
                  min={1}
                  max={64}
                  step={1}
                  precision={0}
                  onChange={(value) => setRuntimeDraft((current) => ({
                    ...current,
                    max_dicom_frames_per_file: value,
                  }))}
                  style={{ width: '100%' }}
                />
                <Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
                  max_dicom_frames_per_file：每个 DICOM 最多抽取多少帧生成图片（多帧序列会均匀抽样）。
                </Text>
              </label>
              <label>
                <Text style={{ display: 'block', marginBottom: 6 }}>单次聊天 DICOM 最大图像数</Text>
                <InputNumber
                  value={runtimeDraft.max_dicom_model_images}
                  min={1}
                  max={256}
                  step={1}
                  precision={0}
                  onChange={(value) => setRuntimeDraft((current) => ({
                    ...current,
                    max_dicom_model_images: value,
                  }))}
                  style={{ width: '100%' }}
                />
                <Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
                  max_dicom_model_images：本轮请求最多把多少张 DICOM 派生图真正塞进模型。
                </Text>
              </label>
              <label>
                <Text style={{ display: 'block', marginBottom: 6 }}>派生图最大边长（像素）</Text>
                <InputNumber
                  value={runtimeDraft.max_image_long_side}
                  min={256}
                  max={4096}
                  step={64}
                  precision={0}
                  onChange={(value) => setRuntimeDraft((current) => ({
                    ...current,
                    max_image_long_side: value,
                  }))}
                  style={{ width: '100%' }}
                />
                <Text type="secondary" style={{ display: 'block', marginTop: 6, fontSize: 12 }}>
                  max_image_long_side：送入模型前把图像长边缩到该像素上限，间接减少每张图占用的视觉 token。
                </Text>
              </label>
            </div>
            <Button
              type="primary"
              icon={<SaveOutlined />}
              loading={runtimeSaving}
              disabled={!runtimeDraftValid}
              onClick={saveRuntimeConfig}
              style={{ marginTop: 16 }}
            >
              保存运行时配置
            </Button>
            <Alert
              type="info"
              showIcon
              message="所有 DICOM 文件均解析，超额帧均匀抽样。运行时配置重启恢复环境默认。"
              style={{ marginTop: 16 }}
            />
          </div>
          <div style={sectionStyle}>
            <Title level={5} style={{ marginTop: 0 }}>只读摄取限制</Title>
            <Descriptions bordered size="small" column={2} items={limitItems} />
          </div>
        </>
      )}
    </Space>
  );

  const promptTab = (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div style={sectionStyle}>
        <Title level={5} style={{ marginTop: 0 }}>任务模式</Title>
        <Select
          value={taskMode}
          onChange={onTaskModeChange}
          style={{ width: '100%' }}
          options={taskModes.map((mode) => ({
            value: mode.id,
            label: mode.label || mode.id,
            title: mode.description,
          }))}
        />
        <TextArea
          value={systemPromptText}
          onChange={(event) => onSystemPromptTextChange(event.target.value)}
          autoSize={{ minRows: 16, maxRows: 28 }}
          placeholder="输入当前任务的 System Prompt"
          style={{ marginTop: 14, fontFamily: 'monospace', fontSize: 13 }}
        />
        <Space style={{ width: '100%', justifyContent: 'space-between', marginTop: 14 }}>
          <Text type="secondary">保存为当前任务的运行时覆盖，重启恢复默认。</Text>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={promptSaving}
            onClick={saveTaskPrompt}
          >
            保存任务 Prompt
          </Button>
        </Space>
      </div>
    </Space>
  );

  const attachmentCacheTab = (
    <AttachmentCacheManager
      apiBase={apiBase}
      active={open && activeTab === 'attachment-cache'}
    />
  );

  return (
    <ConfigProvider theme={providerTheme}>
      <Drawer
        title={(
          <Space>
            <SettingOutlined />
            <span>系统配置</span>
          </Space>
        )}
        open={open}
        onClose={onClose}
        placement="right"
        width="min(1120px, 100vw)"
        getContainer={false}
        rootStyle={{ position: 'absolute' }}
        styles={{
          header: {
            background: 'var(--t-card)',
            borderBottom: '1px solid var(--t08)',
          },
          body: {
            background: 'var(--t11)',
            color: 'var(--t07)',
          },
        }}
      >
        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            { key: 'model', label: '模型', children: modelTab },
            { key: 'inference', label: '推理参数', children: inferenceTab },
            { key: 'dicom', label: '多源与 DICOM', children: dicomTab },
            { key: 'attachment-cache', label: '附件缓存', children: attachmentCacheTab },
            { key: 'prompt', label: '任务 Prompt', children: promptTab },
          ]}
        />
      </Drawer>
    </ConfigProvider>
  );
}

export default SystemConfigDrawer;
