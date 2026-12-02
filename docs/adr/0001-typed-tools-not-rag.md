# 0001 · Exact answers from typed tools and finance code

## Context
Borrowers ask about their own loan: next EMI, amount outstanding, foreclosure amount today, payment status. Each question has one right answer, held in the loan system and often computed as of today. The brief warns against "an LLM connected to a vector database".

## Decision
The model chooses among typed, parameterised tools (`get_loan_summary`, `quote_foreclosure`, `get_statement`, …). Tools read the LMS and CRM over HTTP; plain `Decimal` code in `finance/` does all arithmetic; policy questions read a per-product table. The model never computes and never chooses the customer.

## Alternatives considered
- **RAG over documents:** retrieves similar text; cannot compute a balance as of today; no ownership guarantee.
- **Text-to-SQL:** invalid or unsafe queries, unpredictable latency, and no per-customer scoping. Published finance-assistant work (FinAI Data Assistant, CIKM'25) reports function calling over vetted queries beats text-to-SQL on accuracy and latency.

## Consequences
- Answers are exact and testable with unit tests.
- Each new kind of question needs a tool or a policy row (usually 15–20 minutes; see CHANGE-REQUESTS).
- Open-ended questions outside the tools get a polite "I can't help with that here" or a request to a person.
