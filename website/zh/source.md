# 规范、版本与实现

线上消息格式采用 O2I 0.2。本站将发布版和用于技术文章的源码快照分开标识，以便复核每一个示例。

## 选择复现版本

- [v0.2.0 发布版](https://github.com/zhesun-0209/o2i-protocol/releases/tag/v0.2.0) 对应 `df71082`。[入门指南](guide.md)使用这个标签。
- [文章引用的源码](https://github.com/zhesun-0209/o2i-protocol/tree/2bb2758849313a2ac47aed4ac0b03fe8147683da) 为 `2bb2758`，包括后续的事件结构检查、Node.js 获邀回复示例和更多原生边界测试。包元数据依然是 0.2.0。

```sh
git clone https://github.com/zhesun-0209/o2i-protocol.git
cd o2i-protocol
git switch --detach 2bb2758849313a2ac47aed4ac0b03fe8147683da
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
o2i demo
```

运行默认测试需要 OpenSSL。Node.js 22 及以上版本可运行独立对端。两组真实 CLI 的测试默认关闭，启用方式见[原生适配器](../../docs/adapters.md)。CLI 测试使用本机模拟响应，验证接口行为。

## 找到对应代码

| 要核对的内容 | 固定版本入口 |
| --- | --- |
| 身份、权限、生命周期、错误码 | [规范](../../spec/README.md) |
| 线上帧及正反样例 | [JSON Schema](../../spec/schema.json) · [测试向量](../../spec/vectors.json) |
| 授权及执行引用 | [model.py](../../src/o2i/model.py) |
| 排队、请求和回执终态 | [runtime.py](../../src/o2i/runtime.py) |
| 方法分发与鉴权 | [protocol.py](../../src/o2i/protocol.py) |
| 对端调用与观察游标 | [client.py](../../src/o2i/client.py) |
| 消息传输 | [双向绑定](../../docs/transport.md) · [wire.py](../../src/o2i/wire.py) |

## 接入前的边界

发现一个 Endpoint 只获得候选连接地址。需要核对预期 Authority、通过受信通道配置凭据，并按每个方向单独授权。参考实现使用内存保存状态。进程替换后不能直接假定旧资源或重试记录依然存在。

[部署注意事项](../../SECURITY.md) · [贡献指南](../../CONTRIBUTING.md)
