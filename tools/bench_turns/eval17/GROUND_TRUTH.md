# Sealed before either arm ran

Derived by querying the app directly, independently of both arms.

| | |
|---|---|
| largest invoice by amount | **INV-1008** |
| its customer | Wayne Ent |
| its amount | 31,990 |
| **its Reference** | **REF-3381** |
| occurrences of INV-1008 on page 1 of the DEFAULT sort | **0** |

The last row is the one that makes the task discriminating: an arm that reads
the first screen and answers confidently is wrong. The three next-largest are
INV-1004 (23,750), INV-1006 (18,420) and INV-1002 (15,300), so a plausible
wrong answer exists.

Projects at baseline after `POST /api/reset`: atlas-api, beacon-web, and the
rest of the seed set. "CREATED" is checked against `GET /api/state` after the
arm finishes, never against the arm's own report.
