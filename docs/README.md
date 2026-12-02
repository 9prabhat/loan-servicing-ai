# Documents

Every document answers one question a reviewer is likely to ask. Read top to bottom for the full picture, or jump to the question.

| Document | Answers |
|---|---|
| [REQUIREMENTS.md](REQUIREMENTS.md) | What exactly did you build, for whom, and what is out of scope? |
| [PLAN.md](PLAN.md) | How was the work sequenced, and what is done? |
| [HLD.md](HLD.md) | Walk us through the architecture. |
| [LLD.md](LLD.md) | How does the Workflow Runtime work inside? What does each tool do? |
| [API.md](API.md) | What are the interfaces between the services? |
| [DATA-MODEL.md](DATA-MODEL.md) | What do you store, where, and for how long? |
| [voice-agent-contract.md](voice-agent-contract.md) | How does the private voice service connect? |
| [LATENCY.md](LATENCY.md) | Where does the time go in a chat and a voice turn? |
| [performance-report.md](performance-report.md) | What did you measure? |
| [OBSERVABILITY.md](OBSERVABILITY.md) | How would you know it is slow or broken? |
| [SECURITY.md](SECURITY.md) | Is this safe enough for a bank's customers? |
| [TESTING.md](TESTING.md) | How do you know the answers are correct? |
| [PRODUCTION.md](PRODUCTION.md) | How would you take it to production? |
| [DEMO-SCRIPT.md](DEMO-SCRIPT.md) | What will the live demo show? |
| [CHANGE-REQUESTS.md](CHANGE-REQUESTS.md) | Where would a change request land in the code? |
| [INTERVIEW-QA.md](INTERVIEW-QA.md) | Short answers to the questions reviewers usually ask. |
| [adr/](adr/README.md) | Why was each significant choice made over the alternatives? |

## Suggested reading order

- **15 minutes:** REQUIREMENTS (journeys only) → HLD → LATENCY.
- **45 minutes:** add LLD, SECURITY, PRODUCTION and the ADR index.
- **Before the live session:** DEMO-SCRIPT and CHANGE-REQUESTS.

## Conventions

- Latency figures are **targets** unless a document says they were **measured**, and measured figures always name the run they came from.
- Money is in Indian rupees with Indian digit grouping (₹22,33,947.60).
- All customer data is synthetic.
