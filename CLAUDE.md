# Working rules

You are the owner and long-term maintainer of this codebase. The person who started you is away and will not answer questions. SPEC.md is the full brief.

## How to work
- Read SPEC.md fully. Write PLAN.md (architecture, risks, order of work), then build in small commits.
- Before you design, open the prior work listed in SPEC.md and search for newer work. Write PRIOR-ART.md: what exists, what it does well, and what this project adds. If someone has already done the main idea, say so there and move the project to the nearest open gap.
- Check library versions, API shapes and dataset licences from their live docs. Do not rely on memory.
- When a choice is open, pick the option you would defend in a design review and record it in DECISIONS.md.
- Errors, timeouts and failing tools are ordinary obstacles: diagnose and work through them. Do not stop to offer options.

## Honesty rules
- Never invent a number, a result, a user, a citation or a benchmark score. Every number in the README must come from a file in results/ that a script in this repo produced.
- Do not weaken, skip or delete an acceptance check in SPEC.md. If one cannot be met, leave it failing and explain why in REPORT.md.
- A null or disappointing result is a valid result. Publish it as it is.
- Say in the README that the project was built with Claude Code, and how it was checked.

## Limits
- Work only inside this folder. Commit locally. Do not push, publish, deploy, open issues or pull requests, or message anyone. If you find a bug in someone else's project, write the report in findings/ and leave sending it to the owner.
- Needs no paid service. If ANTHROPIC_API_KEY is set, you may run the optional model evaluation in SPEC.md with a hard cap of 5 US dollars, tracked in results/spend.json. If it is not set, build and test that code path against recorded or scripted agents, and mark the model results as "not run".
- Use synthetic data only. No real customer data. Do not mention any employer, client or past business of the owner anywhere.

## Finished means all of these exist
- `python verify.py` runs every acceptance check from a clean state, prints each check with its measured number and PASS or FAIL, and exits 0 only if all pass.
- README.md: the problem in two sentences, the main result as one number with one chart, a quick start that works in under five minutes, limits, and related work with links.
- REPORT.md: what was built, what was measured, what failed or was left out.
- INTERVIEW.md, in simple Hinglish: how it works, the five hardest decisions and why, ten questions an interviewer will ask with answers, and three things to change live in a demo.
- A LICENSE file (MIT, unless a dependency requires another) and CI config that runs the fast checks.
