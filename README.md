# 社区活动通讯台

社区活动中心的讲座组和展讯组交来具名稿件。编辑校样并冻结每期，值班员按订阅逐人交寄。邮件站独立接收、发首执并向模拟收件箱实投。下一班用正式交班单追查稿件版本、原信和实投结果。

## 运行

需要 Python 3.11 标准库。在工程根目录运行平台提供的标准回归入口。

```sh
python3 -B check_project.py
```

运行一天工作日样例。样例和回归在独立临时目录建立两份 SQLite，并通过真实的本机 HTTP 接口操作。

```sh
python3 -B demo.py
```

手工启动时使用两个终端。两个服务只在 `127.0.0.1` 监听，首次启动建表，重复启动保留既有记录。

```sh
mkdir -p local-data
python3 -B -m app.mail.station_http --db local-data/station.sqlite --port 8091
```

```sh
python3 -B -m app.dispatch.console_http --db local-data/console.sqlite --port 8090 --station http://127.0.0.1:8091
```

## 一个工作日

1. 讲座组和展讯组提交两期底稿，编辑为每篇稿件登记稿号和首版正文。
2. 编辑校样并按明示栏序冻结周一、周二刊。即便周一底稿随后修订，交寄仍用冻结版。
3. 值班员登记甲、乙的订阅。两人初始均订讲座和展讯。
4. 邮件站先固定甲的周一双栏原信。该提交的回包丢失，甲的周二尝试此时暂停在首收前。
5. 甲退订讲座。站端变更生效后恢复周二旧尝试，续办时甲只收展讯，乙仍收两栏。重开两端可以领回周一原信。
6. 收件员首投周一信遇到模拟收件箱失败。首执仍可查，交班列出待续投原因。
7. 收件员按待投清单续投，每个首执只登记一封实投。值班员签发两刊交班单。
8. 下一班按交班号复领逐人结果，沿首执和冻结稿件版本回查原信与来源。

## 通讯台 HTTP

请求和响应均为 UTF-8 JSON。POST 传 JSON 对象，GET 使用 URL 查询参数。`talk` 为讲座，`exhibit` 为展讯。稿号、刊号、收件人、收件箱和办理原号使用非空字符串，最长 128 个字符。稿件标题与正文分别最多 200 和 8192 个字符。单刊序列化栏目上限为 512 KiB。

| 方法与路径 | 参数和结果 |
| --- | --- |
| `POST /articles` | `article`, `topic`, `title`, `body`。登记首版并返回版本和录入序。 |
| `POST /articles/revisions` | `article`, `title`, `body`。追加修订。 |
| `GET /articles` | `article` 和可选正整数 `revision`。省略版本时读当前底稿。 |
| `POST /proofs` | `selection`。试排正文和出处。 |
| `POST /editions` | `edition`, `selection`。冻结刊次，同号同参原样复领。 |
| `GET /editions` | `edition`。读取冻结内容及来源。 |
| `POST /readers` | `reader`, `inbox`。登记收件人及唯一模拟收件箱。 |
| `POST /subscriptions` | `reader`, `topic`。有效订阅返回 `active`。临时失联返回 503，可同参重办。 |
| `POST /withdrawals` | `withdrawal`, `reader`, `topic`。退订返回 `pending` 或 `confirmed`，原号可续办。 |
| `GET /withdrawals` | `withdrawal`。读通讯台已登记的办理状态。 |
| `POST /dispatches` | `request`, `edition`, `reader`。登记或同参续办。 |
| `GET /receipts` | `request`。查询交寄结果。 |
| `POST /bundles` | `bundle`, `requests`。把同一收件人的多期原单合成一封，登记或同参续办。 |
| `GET /bundles` | `bundle`。查询合刊办理结果。 |
| `POST /handovers` | `edition`。核对并尝试签发，或复领已有单。 |
| `GET /handovers` | `edition` 或 `number`。读取已签交班单。 |

下面的输入表示先排讲座，再排展讯。各栏内按原始录入序排稿，选择中的 `revision` 可以指定历史版本，省略时使用冻结事务内的当前版本。正文由各稿的标题、换行和原文组成，稿与稿之间留一个空行。信件按冻结栏目排序并附栏目标题。栏目和稿件版本出处随原件返回。

```json
{
  "edition": "monday",
  "selection": [
    {"topic": "talk", "articles": [{"article": "lecture-1", "revision": 1}]},
    {"topic": "exhibit", "articles": [{"article": "display-1"}]}
  ]
}
```

交寄状态有 `pending`、`no_sections`、`accepted`。只有 `accepted` 带成功 `receipt`、实际 `sections`、`body` 和 `sequence`。已有首收优先原样复领。未首收时，通讯台使用当前可核实的资格编候选稿。站端收信和退订共用站内写入顺序，旧候选只有恰好匹配当时完整选栏和冻结出处才可首次接收。站内失效按人按栏跨刊生效。不同原号各自登记一次办理，同一原号绑定收件人和刊次。退订后重订同一栏超出支持范围。

非法参数和空刊使用 400，未知对象使用 404，同号异参或退订后重订使用 409。失败响应的 `error` 字段说明原因。待核和待结是业务结果，有限的连接故障可以用原号查询或重办。

## 邮件站 HTTP

两站 HTTP 接口供本机可信工作台使用。站内 `/subscriptions`、`/withdrawals` 接收通讯台已校验的收件人、收件箱、栏目及办理参数。通讯台通过 `POST /requests` 交接 `request`, `edition`, `reader`, `inbox`, `sections`，其中 `sections` 是完整冻结刊次。站端按刊保存该快照，并按原号绑定刊次和收件人。传入候选通过 `POST /acceptances` 提交 `request`, `edition`, `reader`, `sections`。已登记原号的首次接收只有在候选正文及出处与站内计算完全相同时才成功。候选过期返回 `stale_draft`，可同号续办。可核实的零栏返回 `no_sections`。`GET /acceptances?request=...` 返回站内原件，或返回 `unregistered`、`ready`、`no_sections`。

| 方法与路径 | 参数和结果 |
| --- | --- |
| `GET /backlog` | 待投及待续投项按站端实收整数序排列。 |
| `POST /deliveries` | `receipt`。按首执实投或复领实投结果。 |
| `GET /deliveries` | `receipt`。查询 `pending_delivery`、`retryable` 或 `delivered`。 |
| `POST /deliveries/round` | `{}`。以本轮待投清单的顺序各尝试一次。 |
| `GET /inboxes` | `inbox`。按实投序列出实际收件。 |
| `POST /inboxes/fail-next` | `inbox`。为模拟收件箱设置一次失败，下次实际尝试消耗它。 |

首执、原信和实收序随站内首收一次提交。模拟实投入箱与实投成功也在站内一次提交。交班按签发前登记的逐人办理原号逐项核对。无可寄栏目按已核实的零栏结果结清。仍待核、待投、待续投或实投证据不可查时不给正式号码。签发时若核对范围已变更，则重新办理。正式单冻结本次范围、实投结果和来源，后续查询返回原单。
