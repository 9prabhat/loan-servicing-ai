# 0007 · No-login identity check

## Context
Borrowers should get help without creating an account. The product decision was: identify by loan number, registered mobile or email, then confirm the date of birth. (Father's name was part of the first design and was removed on 2 Dec 2026 at the product owner's request.)

## Decision
The comparison runs in code against the LMS record; the model only extracts the values and never sees the stored ones. Date of birth must match exactly. On a call the agent asks one detail per reply: the identifier first, and only once it sounds complete (a loan number, a 10-digit mobile or an email), the date of birth. Whether the identifier exists is never revealed before the date of birth is checked, so a caller cannot use the first step to find out who is a customer. Replies never say which detail failed or whether the identifier exists. Three failed tries lock that identifier for 30 minutes across conversations, with a callback offer. Before verification the model is offered only `verify_identity`. The verified scope ends after 15 minutes idle.

## Alternatives considered
- **OTP to the registered mobile:** stronger, but needs an SMS gateway and was not the requested experience; kept as a production step-up for risky actions.
- **Account login:** contradicts the brief.

## Consequences
- Weaker than OTP, and weaker than the earlier two-fact check, because a date of birth is easy for relatives or others to know. Offset by the lock, replies that reveal nothing, documents only to contacts on file, and OTP before risky actions in production.
- Follows NIST SP 800-63B guidance on throttling failed attempts.
