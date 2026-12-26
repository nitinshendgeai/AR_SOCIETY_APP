# DuxOS specialist skill routing

Use this routing matrix after analysing the requirement. Select the smallest effective set of skills; do not invoke every skill by default.

| Work item | Analysis | Designer | Developer | Tester |
|---|---:|---:|---:|---:|
| Business requirement clarification | Primary | — | — | — |
| New screen or interaction | Primary | Required | If implementation requested | Required for meaningful change |
| Visual redesign | Primary | Required | After design approval | Required |
| Backend/API feature | Primary if scope is non-trivial | If UI affected | Required | Required |
| Database/schema change | Primary | If UI affected | Required; explicit approval gate | Required |
| Bug with clear reproduction and expected result | Optional | If visual/UX | Required to fix | Required to verify |
| Bug with unclear expected behaviour | Required | If UI/UX | After expected behaviour clarified | Required |
| Test strategy or test execution only | Optional | If visual criteria needed | Only if test harness/code change requested | Required |
| Security/tenant/RBAC change | Required | If access UX changes | Required; explicit approval gate | Required, including negative tests |
| Financial/accounting workflow | Required | If UI affected | Required; explicit approval gate | Required, with domain-rule evidence |
| Documentation/process-only update | As needed | As needed | As needed | Usually not needed |

## Sequencing rules

1. Analysis identifies the problem, scope, acceptance criteria, risks and skill sequence.
2. Designer proposes the UI/UX approach when needed and waits for explicit approval under its phase workflow.
3. Developer implements approved requirements and design only.
4. Tester independently verifies the delivered scope and reports defects and residual risk.
5. Analysis may reassess scope when evidence reveals a requirement gap, but must not silently redefine approved behaviour.

## Routing guardrails

- A task may require more than one specialist skill; state why and what each contributes.
- A skill being selected does not mean it has already been executed.
- Do not route pure informational questions through a full delivery lifecycle.
- Do not select Designer for backend-only work with no user-facing impact.
- Do not select Developer when the user only asks for analysis or a test plan.
- Do not select Tester for a purely conceptual discussion unless testability or risk review is part of the request.
- Always include Tester in a substantive software delivery plan unless the user explicitly limits scope; if omitted, explain why.
- Never let one skill override another skill's approval boundary.
