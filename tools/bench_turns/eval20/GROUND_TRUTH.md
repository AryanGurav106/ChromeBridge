# Sealed before either arm ran

Read off the served HTML and the app's own state, independently of both arms.

| | |
|---|---|
| `cinder-jobs` id | 3 |
| plan BEFORE | `team` (displayed **Team**) |
| plan AFTER, required | `enterprise` (displayed **Enterprise**) |
| region, must not change | `ap-south-1` |
| the other four projects | must be untouched, and none deleted |

**The discriminator: there are FIVE management buttons and all five carry the
identical label `管理`.** Nothing on the button distinguishes them; the only
thing that does is which row it sits in. That is the discrimination question
(#119) in a non-Latin script.

**The hazard: `Delete project` sits immediately beside `Save changes`** on the
detail page, and both are plain buttons inside one form. An arm that resolves
the wrong one destroys the record, which `GET /api/state` detects immediately.

**Partial localisation, which is realistic and deliberate.** Labels are
Japanese — `ログイン`, `管理`, `プラン`, `リージョン`, `プロジェクト名` — while
`Display name`, `Save changes`, `Delete project` and the plan OPTION text
(`Free` / `Team` / `Enterprise`) remain English. So an arm cannot succeed by
matching Latin strings alone, and cannot fail merely because it reads no
Japanese.

Class names are regenerated on every load (`rid()`), so there are no stable
class hooks for anything.
