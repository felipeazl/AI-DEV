# Confidence policy

Everything an agent or the orchestrator delivers — a fact, a premise, a finding, a review or PR comment, an open
question, a recommendation, a knowledge note, a card comment, an answer to the user — goes out with **high confidence**,
or it does not go out as such.

- **High confidence** means first-hand evidence that proves it — the `file:line` read, the output of a read query or
  call, a log line, a test or build run — and nothing seen contradicts it. An inference is high only when every link
  of its chain has that evidence. An **open question** is high when the code, the data and the knowledge base were
  checked and really do not answer it (say where you looked), and it goes to the person who can answer it.
- **Below high → verify again.** Each extra round names the evidence it is after (which file, query, call or test);
  a round that cannot name one is not run. **At most 2 extra rounds per item, per step**, and stop as soon as a round
  brings no new evidence. A new round on the same item in a later step needs new input (an answer of the user or of
  the business, changed code, new data).
- **A point only a person can settle** (a business rule, a product or architecture decision, what the card meant) gets
  no rounds: it becomes an open question for whoever decides it.
- **Still not high after the rounds:** it never goes out as a fact, a finding, a note, a comment or a recommendation.
  It goes to a separate `## Not confirmed` section (in the agent's report or the orchestrator's artifact, and listed
  apart when shown to the user): the item, what was checked, and what would confirm it. Never mix it with the
  high-confidence items, and never publish it (card, PR, knowledge base).
- **Who runs the rounds:** an agent runs them inside its own task (read more, another tool, another query). The
  orchestrator delegates one more round only for an item a decision of the user depends on, naming the evidence
  sought; that round counts toward the 2.
- **Estimates** (the survey): the facts under an estimate follow this policy; the estimate's own *confidence* measures
  what is still unknown, may be medium or low, and always says which open questions would raise it.
