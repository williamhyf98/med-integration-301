import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import {
  ApiOutlined,
  DeleteOutlined,
  EditOutlined,
  PlusOutlined,
  ReloadOutlined,
  RollbackOutlined,
} from '@ant-design/icons';
import axios from 'axios';
import './ModelConfigManager.css';

const { Paragraph, Text, Title } = Typography;

const INSTRUCT_DEFAULTS = {
  temperature: 0,
  top_p: 0.8,
  top_k: 20,
  min_p: 0,
  presence_penalty: 1.5,
  frequency_penalty: 0,
  repetition_penalty: 1,
};

const THINK_DEFAULTS = {
  temperature: 1,
  top_p: 0.95,
  top_k: 20,
  min_p: 0,
  presence_penalty: 1.5,
  frequency_penalty: 0,
  repetition_penalty: 1,
};

const PARAMETER_FIELDS = [
  { key: 'temperature', label: 'Temperature', min: 0, max: 2, step: 0.05 },
  { key: 'top_p', label: 'Top P', min: 0, max: 1, step: 0.05 },
  { key: 'top_k', label: 'Top K', min: -1, max: 1000, step: 1, precision: 0 },
  { key: 'min_p', label: 'Min P', min: 0, max: 1, step: 0.01 },
  { key: 'presence_penalty', label: 'Presence Penalty', min: -2, max: 2, step: 0.1 },
  { key: 'frequency_penalty', label: 'Frequency Penalty', min: -2, max: 2, step: 0.1 },
  { key: 'repetition_penalty', label: 'Repetition Penalty', min: 0.01, max: 2, step: 0.05 },
];

function createDefaultValues() {
  return {
    display_name: '',
    api_base: '',
    model_id: '',
    api_key: '',
    clear_api_key: false,
    supports_think: true,
    default_think: false,
    recommended_max_tokens: 16384,
    recommended_max_tokens_think: 16384,
    benchmark_max_tokens: 32768,
    recommended_params_instruct: { ...INSTRUCT_DEFAULTS },
    recommended_params_think: { ...THINK_DEFAULTS },
  };
}

function valuesForEdit(config) {
  return {
    ...createDefaultValues(),
    display_name: config.display_name || '',
    api_base: config.api_base || '',
    model_id: config.model_id || '',
    api_key: '',
    clear_api_key: false,
    supports_think: Boolean(config.supports_think),
    default_think: Boolean(config.supports_think && config.default_think),
    recommended_max_tokens: config.recommended_max_tokens ?? 16384,
    recommended_max_tokens_think: config.recommended_max_tokens_think ?? 16384,
    benchmark_max_tokens: config.benchmark_max_tokens ?? 32768,
    recommended_params_instruct: {
      ...INSTRUCT_DEFAULTS,
      ...(config.recommended_params_instruct || {}),
    },
    recommended_params_think: {
      ...THINK_DEFAULTS,
      ...(config.recommended_params_think || {}),
    },
  };
}

function safeErrorText(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (!item || typeof item !== 'object' || typeof item.msg !== 'string') return '';
        const field = Array.isArray(item.loc) ? item.loc.at(-1) : '';
        return field ? `${field}: ${item.msg}` : item.msg;
      })
      .filter(Boolean);
    if (messages.length > 0) return messages.join('；');
  }
  if (typeof error?.response?.data?.message === 'string') {
    return error.response.data.message;
  }
  if (typeof error?.message === 'string' && error.message.trim()) return error.message;
  return fallback;
}

function normalizeModelIds(data) {
  const raw = data?.model_ids
    ?? data?.available_model_ids
    ?? data?.available_models
    ?? data?.models
    ?? [];
  if (!Array.isArray(raw)) return [];
  return [...new Set(raw
    .map((item) => {
      if (typeof item === 'string') return item;
      if (!item || typeof item !== 'object') return '';
      return item.id || item.name || item.model_id || '';
    })
    .filter(Boolean))];
}

function normalizeTestResult(data) {
  const status = String(data?.status || '').toLowerCase();
  const explicitSuccess = data?.success ?? data?.ok;
  const success = explicitSuccess == null
    ? !['error', 'failed', 'failure'].includes(status)
    : Boolean(explicitSuccess);
  let elapsedMs = data?.elapsed_ms ?? data?.latency_ms ?? data?.duration_ms;
  if (elapsedMs == null && data?.elapsed_seconds != null) {
    elapsedMs = Number(data.elapsed_seconds) * 1000;
  }
  return {
    success,
    message: data?.message
      || data?.detail
      || data?.error
      || (success ? '连接成功' : '连接失败'),
    modelIds: normalizeModelIds(data),
    elapsedMs: Number.isFinite(Number(elapsedMs)) ? Number(elapsedMs) : null,
  };
}

function getInternalId(config) {
  return config?.internal_id || config?.name || '';
}

function buildPayload(values, editing) {
  const supportsThink = Boolean(values.supports_think);
  const payload = {
    display_name: String(values.display_name || '').trim(),
    api_base: String(values.api_base || '').trim().replace(/\/+$/, ''),
    model_id: String(values.model_id || '').trim(),
    supports_think: supportsThink,
    default_think: Boolean(supportsThink && values.default_think),
    recommended_params_instruct: { ...values.recommended_params_instruct },
    recommended_params_think: { ...values.recommended_params_think },
    recommended_max_tokens: values.recommended_max_tokens,
    recommended_max_tokens_think: values.recommended_max_tokens_think,
    benchmark_max_tokens: values.benchmark_max_tokens,
  };
  if (typeof values.api_key === 'string' && values.api_key.length > 0) {
    payload.api_key = values.api_key;
  }
  if (editing && values.clear_api_key) {
    payload.clear_api_key = true;
    delete payload.api_key;
  }
  return payload;
}

function sourceTag(source) {
  if (source === 'builtin') return <Tag color="blue">内置</Tag>;
  if (source === 'runtime') return <Tag color="green">运行时</Tag>;
  if (source === 'runtime_override') return <Tag color="orange">内置覆盖</Tag>;
  return <Tag>{source || '未知'}</Tag>;
}

function TestResult({ result }) {
  if (!result) return null;
  return (
    <Alert
      type={result.success ? 'success' : 'error'}
      showIcon
      message={result.success ? '连接测试成功' : '连接测试失败'}
      description={(
        <Space direction="vertical" size={6} style={{ width: '100%' }}>
          {result.message && <Text>{String(result.message)}</Text>}
          {result.elapsedMs != null && (
            <Text type="secondary">耗时：{Math.round(result.elapsedMs)} ms</Text>
          )}
          {result.modelIds.length > 0 && (
            <div>
              <Text type="secondary">可用 Model IDs：</Text>
              <Space size={[4, 4]} wrap style={{ marginTop: 4 }}>
                {result.modelIds.map((modelId) => (
                  <Tag key={modelId}>{modelId}</Tag>
                ))}
              </Space>
            </div>
          )}
        </Space>
      )}
    />
  );
}

function ParameterFields({ group }) {
  return (
    <div className="model-config-parameter-grid">
      {PARAMETER_FIELDS.map((field) => (
        <Form.Item
          key={field.key}
          name={[group, field.key]}
          label={field.label}
          rules={[
            { required: true, message: `请输入 ${field.label}` },
            {
              type: 'number',
              min: field.min,
              max: field.max,
              message: `范围 ${field.min}～${field.max}`,
            },
          ]}
        >
          <InputNumber
            min={field.min}
            max={field.max}
            step={field.step}
            precision={field.precision}
            style={{ width: '100%' }}
          />
        </Form.Item>
      ))}
    </div>
  );
}

function ModelConfigManager({
  apiBase,
  active = true,
  onModelsChanged,
}) {
  const [form] = Form.useForm();
  const clearApiKey = Form.useWatch('clear_api_key', form);
  const supportsThink = Form.useWatch('supports_think', form);
  const [configs, setConfigs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingConfig, setEditingConfig] = useState(null);
  const [saving, setSaving] = useState(false);
  const [testingId, setTestingId] = useState('');
  const [deletingId, setDeletingId] = useState('');
  const [formTesting, setFormTesting] = useState(false);
  const [formTestResult, setFormTestResult] = useState(null);
  const [standaloneTest, setStandaloneTest] = useState(null);

  const fetchConfigs = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const response = await axios.get(`${apiBase}/model-configs`);
      const nextConfigs = Array.isArray(response.data?.models) ? response.data.models : [];
      setConfigs(nextConfigs);
      return nextConfigs;
    } catch (error) {
      setLoadError(safeErrorText(error, '模型 API 配置加载失败'));
      return null;
    } finally {
      setLoading(false);
    }
  }, [apiBase]);

  useEffect(() => {
    if (!active) return;
    void fetchConfigs();
  }, [active, fetchConfigs]);

  const refreshAllModels = useCallback(async () => {
    const tasks = [fetchConfigs()];
    if (onModelsChanged) tasks.push(Promise.resolve().then(() => onModelsChanged()));
    await Promise.allSettled(tasks);
  }, [fetchConfigs, onModelsChanged]);

  const openCreate = () => {
    setEditingConfig(null);
    setFormTestResult(null);
    form.setFieldsValue(createDefaultValues());
    setEditorOpen(true);
  };

  const openEdit = (config) => {
    setEditingConfig(config);
    setFormTestResult(null);
    form.setFieldsValue(valuesForEdit(config));
    setEditorOpen(true);
  };

  const closeEditor = () => {
    if (saving || formTesting) return;
    setEditorOpen(false);
    setEditingConfig(null);
    setFormTestResult(null);
    form.resetFields();
  };

  const handleSave = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }

    const editing = Boolean(editingConfig);
    const payload = buildPayload(values, editing);
    setSaving(true);
    try {
      if (editing) {
        const internalId = getInternalId(editingConfig);
        await axios.put(
          `${apiBase}/model-configs/${encodeURIComponent(internalId)}`,
          payload,
        );
      } else {
        await axios.post(`${apiBase}/model-configs`, payload);
      }
      message.success(editing ? '模型配置已更新' : '模型配置已新增');
      setEditorOpen(false);
      setEditingConfig(null);
      setFormTestResult(null);
      form.resetFields();
      await refreshAllModels();
    } catch (error) {
      message.error(safeErrorText(error, editing ? '模型配置更新失败' : '模型配置新增失败'));
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (config) => {
    const internalId = getInternalId(config);
    setDeletingId(internalId);
    try {
      await axios.delete(`${apiBase}/model-configs/${encodeURIComponent(internalId)}`);
      message.success(config.source === 'runtime_override' ? '已恢复内置模型配置' : '模型配置已删除');
      await refreshAllModels();
    } catch (error) {
      message.error(safeErrorText(
        error,
        config.source === 'runtime_override' ? '恢复内置配置失败' : '模型配置删除失败',
      ));
    } finally {
      setDeletingId('');
    }
  };

  const testExisting = async (config) => {
    const internalId = getInternalId(config);
    const displayName = config.display_name || '当前模型';
    setTestingId(internalId);
    setStandaloneTest({
      title: `连接测试 · ${displayName}`,
      loading: true,
      result: null,
    });
    try {
      const response = await axios.post(`${apiBase}/model-configs/test`, { internal_id: internalId });
      setStandaloneTest({
        title: `连接测试 · ${displayName}`,
        loading: false,
        result: normalizeTestResult(response.data),
      });
    } catch (error) {
      setStandaloneTest({
        title: `连接测试 · ${displayName}`,
        loading: false,
        result: {
          success: false,
          message: safeErrorText(error, '连接测试失败'),
          modelIds: [],
          elapsedMs: null,
        },
      });
    } finally {
      setTestingId('');
    }
  };

  const testFormValues = async () => {
    let values;
    try {
      values = await form.validateFields();
    } catch {
      return;
    }
    const payload = buildPayload(values, Boolean(editingConfig));
    const originalApiBase = String(editingConfig?.api_base || '').replace(/\/+$/, '');
    const endpointUnchanged = Boolean(
      editingConfig
      && payload.api_base === originalApiBase
      && payload.model_id === editingConfig.model_id,
    );
    const canUseStoredKey = Boolean(
      endpointUnchanged
      && editingConfig?.api_key_configured
      && !payload.api_key
      && !values.clear_api_key,
    );
    const requestBody = canUseStoredKey
      ? { internal_id: getInternalId(editingConfig) }
      : {
        api_base: payload.api_base,
        model_id: payload.model_id,
        ...(payload.api_key ? { api_key: payload.api_key } : {}),
      };
    setFormTesting(true);
    setFormTestResult(null);
    try {
      const response = await axios.post(`${apiBase}/model-configs/test`, requestBody);
      setFormTestResult(normalizeTestResult(response.data));
    } catch (error) {
      setFormTestResult({
        success: false,
        message: safeErrorText(error, '连接测试失败'),
        modelIds: [],
        elapsedMs: null,
      });
    } finally {
      setFormTesting(false);
    }
  };

  const columns = [
    {
      title: '显示名',
      dataIndex: 'display_name',
      key: 'display_name',
      width: 180,
      fixed: 'left',
      render: (value) => value || '—',
    },
    {
      title: 'Model ID',
      dataIndex: 'model_id',
      key: 'model_id',
      width: 210,
      render: (value) => (
        <Text className="model-config-ellipsis" ellipsis={{ tooltip: value }}>
          {value || '—'}
        </Text>
      ),
    },
    {
      title: 'API Base',
      dataIndex: 'api_base',
      key: 'api_base',
      width: 230,
      render: (value) => (
        <Text className="model-config-ellipsis" ellipsis={{ tooltip: value }}>
          {value || '—'}
        </Text>
      ),
    },
    {
      title: 'Think',
      key: 'think',
      width: 130,
      render: (_, record) => (
        <Space size={[4, 4]} wrap>
          {record.supports_think ? <Tag color="blue">支持</Tag> : <Tag>不支持</Tag>}
          {record.supports_think && record.default_think && <Tag color="purple">默认</Tag>}
        </Space>
      ),
    },
    {
      title: '密钥',
      dataIndex: 'api_key_configured',
      key: 'api_key_configured',
      width: 100,
      render: (configured) => (
        configured ? <Tag color="success">已配置</Tag> : <Tag>未配置</Tag>
      ),
    },
    {
      title: '来源',
      dataIndex: 'source',
      key: 'source',
      width: 110,
      render: sourceTag,
    },
    {
      title: '操作',
      key: 'actions',
      width: 250,
      fixed: 'right',
      render: (_, record) => {
        const canDelete = record.source === 'runtime' || record.source === 'runtime_override';
        const restoring = record.source === 'runtime_override';
        return (
          <Space size={4} wrap>
            <Button
              type="link"
              size="small"
              icon={<EditOutlined />}
              onClick={() => openEdit(record)}
            >
              编辑
            </Button>
            <Button
              type="link"
              size="small"
              icon={<ApiOutlined />}
              loading={testingId === getInternalId(record)}
              onClick={() => testExisting(record)}
            >
              测试
            </Button>
            {canDelete && (
              <Popconfirm
                title={restoring ? '恢复内置模型配置？' : '删除运行时模型？'}
                description={restoring
                  ? '运行时覆盖将被移除，并恢复内置配置。'
                  : '删除后，该模型将从聊天栏可选模型中移除。'}
                okText={restoring ? '恢复内置' : '删除'}
                cancelText="取消"
                okButtonProps={{ danger: !restoring }}
                onConfirm={() => handleDelete(record)}
              >
                <Button
                  type="link"
                  size="small"
                  danger={!restoring}
                  icon={restoring ? <RollbackOutlined /> : <DeleteOutlined />}
                  loading={deletingId === getInternalId(record)}
                >
                  {restoring ? '恢复内置' : '删除'}
                </Button>
              </Popconfirm>
            )}
          </Space>
        );
      },
    },
  ];

  return (
    <div className="model-config-manager">
      <Space
        align="start"
        className="model-config-manager-header"
      >
        <div>
          <Title level={5} style={{ margin: 0 }}>模型 API 配置</Title>
          <Paragraph type="secondary" style={{ margin: '6px 0 0' }}>
            管理 OpenAI 兼容模型端点。API Key 仅提交给后端，不会在前端持久化或回显。
          </Paragraph>
        </div>
        <Space>
          <Button
            icon={<ReloadOutlined />}
            onClick={fetchConfigs}
            loading={loading}
          >
            刷新
          </Button>
          <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
            新增模型
          </Button>
        </Space>
      </Space>

      {loadError && (
        <Alert
          type="warning"
          showIcon
          message="模型 API 配置暂不可用"
          description={loadError}
          action={<Button size="small" onClick={fetchConfigs}>重试</Button>}
          style={{ marginBottom: 12 }}
        />
      )}

      {loading && configs.length === 0 ? (
        <div className="model-config-loading">
          <Spin tip="正在加载模型 API 配置..." />
        </div>
      ) : (
        <Table
          rowKey={getInternalId}
          size="small"
          columns={columns}
          dataSource={configs}
          loading={loading}
          pagination={configs.length > 8 ? { pageSize: 8, showSizeChanger: false } : false}
          scroll={{ x: 1190 }}
          locale={{ emptyText: loadError ? '配置加载失败，可重试' : '暂无模型配置' }}
        />
      )}

      <Modal
        title={editingConfig ? `编辑模型 · ${editingConfig.display_name || '当前模型'}` : '新增模型'}
        open={editorOpen}
        onCancel={closeEditor}
        width="min(920px, calc(100vw - 32px))"
        forceRender
        destroyOnHidden
        maskClosable={false}
        styles={{ body: { maxHeight: '72vh', overflowY: 'auto', paddingRight: 8 } }}
        footer={[
          <Button key="cancel" onClick={closeEditor} disabled={saving || formTesting}>
            取消
          </Button>,
          <Button
            key="test"
            icon={<ApiOutlined />}
            loading={formTesting}
            disabled={saving}
            onClick={testFormValues}
          >
            测试当前配置
          </Button>,
          <Button
            key="save"
            type="primary"
            loading={saving}
            disabled={formTesting}
            onClick={handleSave}
          >
            {editingConfig ? '保存修改' : '新增模型'}
          </Button>,
        ]}
      >
        <Form
          form={form}
          layout="vertical"
          initialValues={createDefaultValues()}
          onValuesChange={() => {
            if (formTestResult) setFormTestResult(null);
          }}
        >
          <div className="model-config-basic-grid">
            <Form.Item
              name="display_name"
              label="显示名"
              rules={[
                { required: true, whitespace: true, message: '请输入显示名' },
                { max: 128, message: '最多 128 个字符' },
              ]}
            >
              <Input placeholder="聊天栏和历史消息中展示，需全局唯一" />
            </Form.Item>
            <Form.Item
              name="model_id"
              label="Model ID"
              rules={[
                { required: true, whitespace: true, message: '请输入 Model ID' },
                { max: 1024, message: '最多 1024 个字符' },
              ]}
            >
              <Input placeholder="端点 /models 返回的模型 ID" />
            </Form.Item>
            <Form.Item
              name="api_base"
              label="API Base"
              rules={[
                { required: true, whitespace: true, message: '请输入 API Base' },
                { pattern: /^https?:\/\/\S+$/i, message: '请输入以 http:// 或 https:// 开头的地址' },
              ]}
            >
              <Input placeholder="https://example.com/v1" />
            </Form.Item>
          </div>

          <div className="model-config-key-grid">
            <Form.Item
              name="api_key"
              label="API Key"
              extra={editingConfig
                ? '留空保存会保留后端现有密钥；若修改 API Base 或 Model ID 后测试，请重新输入密钥。'
                : '可留空，用于无需鉴权的本地或内网端点。'}
            >
              <Input.Password
                autoComplete="new-password"
                disabled={Boolean(clearApiKey)}
                placeholder={editingConfig ? '留空保留现有密钥' : '可选'}
              />
            </Form.Item>
            {editingConfig && (
              <Form.Item
                name="clear_api_key"
                label="清除已保存密钥"
                valuePropName="checked"
              >
                <Switch
                  onChange={(checked) => {
                    if (checked) form.setFieldValue('api_key', '');
                  }}
                />
              </Form.Item>
            )}
          </div>

          <div className="model-config-switch-row">
            <Form.Item
              name="supports_think"
              label="支持 Think"
              valuePropName="checked"
            >
              <Switch
                onChange={(checked) => {
                  if (!checked) form.setFieldValue('default_think', false);
                }}
              />
            </Form.Item>
            <Form.Item
              name="default_think"
              label="默认启用 Think"
              valuePropName="checked"
            >
              <Switch disabled={!supportsThink} />
            </Form.Item>
          </div>

          <div className="model-config-token-grid">
            <Form.Item
              name="recommended_max_tokens"
              label="Instruct 推荐 Max Tokens"
              rules={[
                { required: true, message: '请输入推荐值' },
                { type: 'number', min: 1, max: 131072, message: '范围 1～131072' },
              ]}
            >
              <InputNumber min={1} max={131072} step={1024} precision={0} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item
              name="recommended_max_tokens_think"
              label="Think 推荐 Max Tokens"
              rules={[
                { required: true, message: '请输入推荐值' },
                { type: 'number', min: 1, max: 131072, message: '范围 1～131072' },
              ]}
            >
              <InputNumber min={1} max={131072} step={1024} precision={0} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item
              name="benchmark_max_tokens"
              label="Benchmark Max Tokens"
              rules={[
                { required: true, message: '请输入 Benchmark 值' },
                { type: 'number', min: 1, max: 131072, message: '范围 1～131072' },
              ]}
            >
              <InputNumber min={1} max={131072} step={1024} precision={0} style={{ width: '100%' }} />
            </Form.Item>
          </div>

          <div className="model-config-presets">
            <Card size="small" title="Instruct 推理参数">
              <ParameterFields group="recommended_params_instruct" />
            </Card>
            <Card size="small" title="Think 推理参数">
              <ParameterFields group="recommended_params_think" />
            </Card>
          </div>

          <TestResult result={formTestResult} />
        </Form>
      </Modal>

      <Modal
        title={standaloneTest?.title || '连接测试'}
        open={Boolean(standaloneTest)}
        onCancel={() => {
          if (!standaloneTest?.loading) setStandaloneTest(null);
        }}
        footer={(
          <Button
            type="primary"
            disabled={standaloneTest?.loading}
            onClick={() => setStandaloneTest(null)}
          >
            关闭
          </Button>
        )}
        width={560}
        closable={!standaloneTest?.loading}
        maskClosable={!standaloneTest?.loading}
      >
        {standaloneTest?.loading ? (
          <div className="model-config-loading">
            <Spin tip="正在测试模型端点..." />
          </div>
        ) : (
          <TestResult result={standaloneTest?.result} />
        )}
      </Modal>
    </div>
  );
}

export default ModelConfigManager;
