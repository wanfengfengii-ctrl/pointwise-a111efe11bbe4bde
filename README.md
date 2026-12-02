# 榆桥社区接驳结算服务

司机登记实际乘车，站务补登漏记的同日换乘，乘客用日账核对应收和实际点数。乘车、报价、补登与日账保存在主库。账户、扣退流水和钱包首执由独立的钱包服务提交。

## 运行

使用 Python 3.11 标准库。从项目根目录运行完整回归和演示。

```sh
python3 -B check_project.py
python3 -B -m examples.replay
```

完整回归入口由项目控制台提供，发现 `tests` 包下的原测试。单独导出的工程可用 `python3 -B -m unittest discover -s tests -t .` 直接发现同一套测试。演示启动环回 HTTP 服务与临时数据库，办理两程、签出旧日账、补登退差、签出新日账，再重开复领并核对实账。`POINTWISE_SCENARIO` 记录断言后的实际结果。

需要长期运行时，在两个终端分别启动服务。

```sh
python3 -B -m wallet.service --db wallet.sqlite3 --seed examples/fixtures.json --port 8766
python3 -B -m settlement.service --db main.sqlite3 --wallet-url http://127.0.0.1:8766 --port 8765
```

两个数据库路径应各自独立。重复初始化只给缺失账户应用期初点数。钱包端口供信任的服务调用方使用，乘客用主服务读账。

## JSON HTTP

POST 使用 JSON 对象。日期为严格的 `YYYY-MM-DD`，身份字段和站名去掉首尾空白。URL 路径内的标识应做 URL 编码。成功响应和业务错误均为 JSON 对象，错误使用 `error` 字段。

| 服务与路由 | 输入和正常结果 |
| --- | --- |
| 主服务 `POST /board` | `ride_id`、`rider_id`、`day`、`board_stop`。返回开程回执和登记序号。 |
| 主服务 `POST /alight` | `ride_id`、`alight_stop`、可选 `predecessor_id`。返回固定完程原据、初次计价和扣款命令。钱包已核时返回原执，资金未确认时返回 202，可重投原请求。 |
| 主服务 `GET /quote?rider_id=A&day=2026-11-12` | 返回 `quote_id`、分程计价依据和 `total_points`。`GET /quote/{quote_id}` 复读已发行报价。 |
| 钱包 `POST /pay` | `operation_id`、`kind`、`rider_id`、`day`、`ride_id`、`points`、`quote_id`。`kind` 为 `debit` 或 `refund`，退款额外要求 `source_operation_id`。返回固定原执，其中包含分录、提交时余额和日净扣。 |
| 钱包 `GET /receipt/{operation_id}` | 按原号读实扣或退款原执。 |
| 钱包 `GET /ledger?rider_id=A&day=2026-11-12` | 同一次读取返回按记账序号排列的实账、日净扣和账户余额。 |
| 主服务 `POST /amend` | `amendment_id`、`rider_id`、`day`、`ride_id`、`predecessor_id`。唯有核对实际结果后发结清首执，待查返回 202 且没有 `receipt`。 |
| 主服务 `GET /status/amendment/{amendment_id}` | 查看待查或按原号读结清结果。查询无资金副作用。 |
| 主服务 `GET /status/payment/{operation_id}` | 查实账原执。钱包暂不可读取时返回 202，无原执。 |
| 主服务 `POST /statement` | `rider_id`、`day`。按实际凭据签出新日账，返回 201 和 `statement_id`。 |
| 主服务 `GET /statement/{statement_id}` | 按原账单号读取签发时的固定正文。 |
| 主服务 `POST /waiver` | `waiver_id`、`rider_id`、`day`。办理停运日整日免收（见 `WAIVER.md`），成功返回 200 与组回执，结果未明返回 202。 |
| 主服务 `GET /status/waiver/{waiver_id}` | 查看或按号复领全免结果，查询无资金副作用。 |
| 钱包 `POST /waiver` | 同上三项身份字段。按各原扣剩余可退点数整组退清，返回组回执。 |

未知程、原执、补登或账单返回 404。无效前程和超额或错归属的退款返回 422。同号异参和余额不足返回 409，非法字段及日期返回 400。服务无法取得签账凭据时返回 503。

全免按 `WAIVER.md`：受理后该乘客日的开程与补登冻结，其他乘客日照常；生效后当前报价每程应收为零并带 `waiver_id`，新签日账列出同一份组回执。

## 计费、退差与日账

用持久开程顺序确定同一乘客同日的程序。报价只列已完程。换乘前程须已完、同人同日且排在目标程之前。第一程及普通程收 4 点，第二程有正式换乘收 1 点。第三程起按普通程计点。空日应收 0。点数用整数，业务日期来自输入。

初次完程保留原票价和扣款命令，主库提交后才向钱包投递。原号重投可复读已发生的原扣款，未查到首执表示当前未有可读原执。补登保存正式换乘和两版报价后，按原扣款号核对当日原扣。退款仅引用目标程原扣，累计退款受原扣上限约束。补登先保存退款命令，再投递并核回实退和实际净额。零差额不投递扣退。结清结果和原支付首执分别保存在各自的库。待查期间可登记新开程并重投已完程，同乘客同日的新完程及新补登稍后办理，其他乘客可继续处理。

示例 A 的两程各实扣 4 点。首份账单显示应收和净扣 8。站务确认 R1 是 R2 的前程后，新应收为 4 加 1。钱包按第二程原扣退 3 点，余额为 15，日净扣为 5。新日账按实际顺序显示扣 4、扣 4、退 3，并保留原程及退款来源。旧账单可按原号读取原正文。
