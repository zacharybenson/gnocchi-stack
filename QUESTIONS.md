# How gnocchi asks questions

`/gnocchi-stack:setup` and `/gnocchi-stack:judge` follow this format for every question. The goal: the owner always knows **what this ends in**, **how many questions are left**, and **what each answer decides**.

## 1. Open with the map, before the first question

Say where this ends and how long it takes, then what you already know:

```
Judging #3: Monthly budget warnings

Where this ends: a verdict (BUILD, SHRINK, NOT_YET or NO). If we build, you
also get a brief: the goal, what's out of scope, and the checks that prove
it works. That brief is exactly what the build follows.

Size: small, so 5 questions (about 2 minutes).

What I already know:
  · TASTE.md: "a one-person tool; no network features"
  · The issue asks for 4 things: a warning, categories, email alerts, a chart
```

## 2. Every question is multiple choice, with a counter and a "Decides" line

- Start with `Question N of M`, a progress bar (`■■□□□`), and `Decides: <which part of the result this answer sets>`, for example "the SCOPE (what gets built and what's cut)", "the CHECKS", or "the 'we say no to' line of TASTE.md".
- Give 2 to 4 options, written from what you know about this request (never generic). Put your recommendation first and mark it `(Recommended)`.
- In each option's description, say why, and what it leads to: the verdict it points toward, what gets cut, or what extra question it adds. For example: "That makes this a SHRINK: categories, email and the chart are cut."
- The owner can always answer in their own words instead.

**If the app has a multiple-choice tool** (Claude Code's AskUserQuestion), use it: one question per call, with the header chip `Q2/5 Scope`, and the counter and Decides line at the start of the question text. Don't use the option `preview` field.

**Otherwise** (Cursor, Conductor, anything else), write the same question as text and wait for the reply:

```
Question 2 of 5  ■■□□□          Decides: the SCOPE (what gets built and what's cut)

The issue asks for 4 things. Which are worth building now?

  A) Just the budget warning (recommended)
     The smallest version that solves the real pain. Makes this a SHRINK.
  B) Warning plus per-category budgets
     Needs categories, which tally doesn't have yet. About 2x the work.
  C) All 4 as asked
     Email breaks TASTE.md's "no network features".
  D) None of it right now
     Makes this NOT_YET; you'd say what would change your mind.

Type a letter, or say it in your own words.
```

## 3. After each answer, show what it did

One line on the effect, then the result so far and the questions left:

```
→ Just the warning. That makes this a SHRINK: categories, email and the chart are cut.

  Brief so far                                  Questions left: 3  ■■□□□
    Verdict:       SHRINK
    Goal:          warn when the month's total goes over a set budget
    Out of scope:  categories, email, charts
    Checks:        next question decides these
```

For setup, "so far" is the TASTE.md draft, filling in line by line.

## 4. Keep the count honest

- When the request already answers a question, skip it, lower the total, and say so: `Question 3 of 4 ■■■□ (skipped "who is it for?": the issue says it's for you)`.
- When an answer adds a question, raise the total and say why: `Questions left: 3 (+1 about categories)`.
- When the total can't be known up front (the large interview), say "about 8", and update it as you go.
