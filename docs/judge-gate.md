# Judge gate

The build step gets written only if the judge passes this test (CEO D20).

1. Pick 5 real ideas or issues, mixed: at least one you'd build, one you'd shrink, and one you'd turn down.
2. **Before running the judge**, fill in "Your verdict" and "Why" for all 5. Don't change them afterwards.
3. Run `/gnocchi-stack:judge #<n>` (or `"idea"`) on each, and fill in the rest.
4. **Pass:** at least 4 of 5 rows are "match" or "better". Then post the verdicts with `/gnocchi-stack:post-verdict`.

| # | Idea / issue | Your verdict | Why (one line) | Judge verdict | Match / better / worse | Notes (questions it asked, checks it wrote) |
|---|---|---|---|---|---|---|
| 1 | | | | | | |
| 2 | | | | | | |
| 3 | | | | | | |
| 4 | | | | | | |
| 5 | | | | | | |

"Better" means the judge made a different call that you now agree with. Note why, since that's taste you may want to add to TASTE.md.

Also note, for any BUILD or SHRINK: did its checks fail on today's code? A check that already passes proves nothing.

**Result:** __ / 5. Continue to build: yes / no
