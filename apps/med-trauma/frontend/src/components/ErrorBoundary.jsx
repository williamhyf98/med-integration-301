import React from 'react';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error('[WarTraumaDemo]', error, info);
  }

  render() {
    const { error } = this.state;
    if (!error) return this.props.children;

    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'grid',
          placeItems: 'center',
          padding: 24,
          background: '#f4f7fb',
          color: '#1c2c47',
          fontFamily: "'PingFang SC','Microsoft YaHei',system-ui,sans-serif",
        }}
      >
        <div
          style={{
            maxWidth: 520,
            width: '100%',
            padding: '28px 32px',
            borderRadius: 14,
            background: '#fff',
            border: '1px solid #e2e8f2',
            boxShadow: '0 8px 28px rgba(40,60,100,0.08)',
          }}
        >
          <div style={{ fontSize: 18, fontWeight: 800, marginBottom: 8 }}>页面加载失败</div>
          <p style={{ margin: '0 0 16px', fontSize: 14, lineHeight: 1.65, color: '#42536e' }}>
            界面遇到运行时错误。请刷新页面重试；若问题持续，请将下方信息反馈给开发同事。
          </p>
          <pre
            style={{
              margin: 0,
              padding: '12px 14px',
              borderRadius: 8,
              background: '#f3f6fb',
              border: '1px solid #e2e8f2',
              fontSize: 12,
              lineHeight: 1.5,
              overflow: 'auto',
              whiteSpace: 'pre-wrap',
              wordBreak: 'break-word',
            }}
          >
            {error?.message || String(error)}
          </pre>
          <button
            type="button"
            onClick={() => window.location.reload()}
            style={{
              marginTop: 18,
              padding: '10px 18px',
              borderRadius: 8,
              border: 'none',
              background: 'linear-gradient(135deg,#2f7bff,#1c4fb0)',
              color: '#fff',
              fontSize: 14,
              fontWeight: 600,
              cursor: 'pointer',
            }}
          >
            刷新页面
          </button>
        </div>
      </div>
    );
  }
}
