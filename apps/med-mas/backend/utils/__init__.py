"""utils: 大模型客户端、RAG 客户端、日志等横切基建。

铁律（对标 ARCHITECTURE.md §2.3）：
    - 业务代码不得直接引入 openai / httpx 与 LLM/RAG 通信。
    - 所有大模型调用统一走 llm_client.LLMClient；
    - 所有 RAG 调用统一走 rag_client.RAGClient。
"""
