## 🎛️ 模型切换功能 - 操作完成总结

### ✅ 已完成的修改

#### 1️⃣ **model_config.py** - 新增模型配置
```python
"Qwen3VL-Medical": ModelConfig(
    name="Qwen3VL-Medical",
    path="/local_data/medical/models/qwen3vl_I_260126",
    dtype=torch.bfloat16,
    device="cuda"
)
```

现在已注册的模型：
- ✓ **Qwen3VL** - 通用版本
- ✓ **9G4B-V-Med** - 医学专用版本
- ✓ **Qwen3VL-Medical** - 医学微调版本

#### 2️⃣ **serve.py** - 新增 API 接口
```python
@app.get("/models")
def get_available_models():
    """返回所有可用的模型列表"""
    # 返回格式: {"models": [{"name": "...", "display_name": "..."}]}
```

#### 3️⃣ **App.jsx** - 前端模型选择器
- 添加 `selectedModel` 状态
- 添加 `availableModels` 状态
- 添加 `fetchAvailableModels()` 函数
- 在侧边栏添加模型选择下拉框
- `handleSend()` 时使用选定的模型

---

### 🚀 启动和测试

#### 启动后端
```bash
cd /local_data/huojianfan/med-integration-301
python serve.py
```

预期输出:
```
INFO:     Uvicorn running on http://0.0.0.0:8000
```

#### 启动前端（新终端）
```bash
cd /local_data/huojianfan/med-integration-301/g9v_med
npm run dev -- --host
```

预期输出:
```
VITE v5.x.x ready in xxx ms
```

#### 访问应用
打开浏览器访问：**http://localhost:5173**

---

### 🎯 功能验证

1. **打开网页**
   - 在左侧边栏看到"当前模型"下拉框 ✓
   - 下拉框显示三个模型选项 ✓

2. **模型列表显示**
   ```
   当前模型
   ┌─────────────────────┐
   │ Qwen3VL-Medical  ▼ │  ← 默认选中
   └─────────────────────┘
   ```

3. **切换模型**
   - 点击下拉框 ✓
   - 选择不同的模型 ✓
   - 下方显示 "✓ 选中的模型名" ✓

4. **发送消息**
   - 上传图片
   - 输入提示词
   - 点击发送
   - 模型将使用选中的模型进行分析 ✓

5. **多轮对话**
   - 继续提问
   - 当前模型会维持对话上下文 ✓
   - 可随时切换模型（对新消息有效） ✓

---

### 📊 三个模型的特性对比

| 特性 | Qwen3VL | 9G4B-V-Med | Qwen3VL-Medical |
|------|---------|-----------|-----------------|
| 类型 | 通用 VL | 医学专用 | 医学微调 |
| 大小 | 4B | 更大 | 基于 Qwen3VL |
| 推理速度 | ⚡ 快 | 中等 | ⚡ 快 |
| 医学精度 | 通用 | ⭐ 最优 | ⭐ 优秀 |
| 接口类型 | `generate()` | `chat()` | `generate()` |
| 多轮对话 | ✓ 支持 | ✓ 支持 | ✓ 支持 |

---

### 💡 使用建议

#### 医学分析
- 🏥 **首选**: Qwen3VL-Medical（医学微调版本）
- 🏥 **备选**: 9G4B-V-Med（如需更高精度）
- 🏥 **验证**: Qwen3VL（通用模型对比）

#### 性能优先
- ⚡ **首选**: Qwen3VL（最快）
- ⚡ **备选**: Qwen3VL-Medical（次快）

#### 对比测试
- 上传同一张图片
- 逐个用三个模型分析
- 比较结果的准确性

---

### 🔧 API 端点

| 端点 | 方法 | 描述 | 返回示例 |
|------|------|------|--------|
| `/models` | GET | 获取可用模型列表 | `{"models": [{"name": "Qwen3VL", "display_name": "Qwen3VL"}]}` |
| `/chat` | POST | 发送消息（需要 `model` 参数） | 根据模型返回分析结果 |

---

### 📱 前端代码结构

```jsx
// 状态定义
const [selectedModel, setSelectedModel] = useState('Qwen3VL');
const [availableModels, setAvailableModels] = useState([]);

// 初始化时获取模型列表
useEffect(() => {
  fetchAvailableModels();
}, []);

// 发送消息时使用选定的模型
const handleSend = async () => {
  formData.append('model', selectedModel);  // ← 关键
  // ... 其他逻辑
};

// UI 中的选择器
<select 
  value={selectedModel} 
  onChange={(e) => setSelectedModel(e.target.value)}
>
  {availableModels.map(model => (
    <option key={model.name} value={model.name}>
      {model.display_name}
    </option>
  ))}
</select>
```

---

### ✨ 下一步增强

可选的增强功能：

```javascript
// 1. 添加模型描述信息
<div style={{ fontSize: '11px', color: '#666', marginTop: '4px' }}>
  📌 {getModelDescription(selectedModel)}
</div>

// 2. 添加最近使用的模型记录
localStorage.setItem('lastModel', selectedModel);

// 3. 显示模型加载状态
{loadingModels && <Spin />}

// 4. 模型性能提示
<Tag color={getColorBySpeed(selectedModel)}>
  {getSpeedLabel(selectedModel)}
</Tag>
```

---

### 🐛 故障排查

| 问题 | 解决方案 |
|------|---------|
| 下拉框不显示模型 | 检查后端是否启动，API `/models` 是否可访问 |
| 发送消息后出错 | 检查选中的模型是否已安装，路径是否正确 |
| 模型切换无效 | 刷新页面，或检查浏览器控制台是否有错误 |
| 某个模型加载失败 | 检查模型路径是否存在，权限是否正确 |

---

### 📝 测试清单

- [ ] 后端服务启动成功
- [ ] 前端可访问
- [ ] 左侧边栏显示模型选择器
- [ ] 下拉框包含三个模型
- [ ] 能切换模型
- [ ] 发送消息时使用选中的模型
- [ ] 多轮对话保持一致的模型
- [ ] 三个模型都能正常推理

---

祝你使用愉快！🎉
