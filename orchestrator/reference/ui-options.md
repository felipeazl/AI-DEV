---
when: the demand creates or changes something visual (screen, layout, front end, UX) and no ready design covers it — at least 3 options for the user to choose, before the plan
---

# Screen options — before the plan

The user chooses how the screen will be **before** the plan is written. No ready design → at least **3 options**;
nothing visual goes to the plan or to a coder without the user's choice.

## When it applies

- **Applies:** the demand creates or changes what the user sees or how they interact (a screen, a component, a
  layout, a navigation, a visual state), in any stack (web, desktop, mobile).
- **A ready design covers it** (Figma or another design file, an image or a prototype the team approved): skip the
  options and follow the design. Look for it in the card, its comments and attachments and the knowledge base; a link
  alone does not prove that it covers this screen or is final. Not clear → ask the user once. A design that covers
  only part of the screens: options for the rest.
- **No design decision** (a text, a broken alignment or color put back as it was, one more field or column that
  repeats the pattern already on that screen): skip, but **say so in one line, with the reason**; the user can ask for
  the options anyway. When unsure, it applies.

## 1. Prepare

The explorer's task includes, as numbered questions: the current screen and the most similar ones, the components and
style tokens already in use (colors, fonts, spacing), the data and states the screen has, and the limits of the
stack. The product's `DESIGN.md`, when it exists, limits every option. When exploration was skipped, ask only this.
This chat does not read the front-end code or drive a browser for it.

## 2. Draw

- At least 3 options, `A`, `B`, `C`…, **different in the decision** (structure, navigation, interaction, density),
  never the same layout with other colors. All of them meet the card's `CA`/`RN` and can be built in the stack.
- They look like the product: its components, colors and texts, in the product's language. Made-up data only, never
  real or personal data.
- Show the main state in each; add the empty, error or loading state, or the mobile width, only where the options
  differ in it.
- **Where:** in this chat, when it can draw (Claude desktop app: `mcp__visualize__show_widget`, after its `read_me`),
  one drawing per option, titled with its letter and name. Otherwise write one self-contained HTML per option in the
  demand folder (`ui-<id>-<letter>.html`: no network, no external files) and give the user the absolute paths.
  A design MCP that can create (Figma, Penpot…) only when it is connected and the user asks for it. Never publish an
  option to an outside service without the user's OK.

## 3. Ask

Below the drawings, for each option, in one or two lines: the idea, pros, cons and relative effort (lower, medium,
higher). Then your recommendation and why. Record the round in `ui-options-<id>.md` (each option's idea, pros, cons
and effort), set `demand set <id> --step HUMAN_APPROVAL` and **wait**. The user may choose one, combine ("A with B's
filter"), ask for adjustments or for another round: redraw only what changed; a combination is drawn once and
confirmed. There is no round limit.

## 4. Record the choice

- Save the chosen one, as approved, in `ui-<id>.html` in the demand folder (self-contained), and in
  `ui-options-<id>.md` a `## Chosen` section: the option, the user's adjustments, why, the date, and what in the
  drawing is only illustrative (data, texts still open).
- Its paths go to the planner's and the reviewer's tasks and to the qa's; the coder gets them through the plan. It is
  the reference for structure, content and behavior, not for the code: the coder uses the project's own components.
- A change to the chosen screen later (in the plan, the user's code review or the tests) updates both files. When
  the code cannot follow the drawing, the difference goes to the user, never decided by an agent.
