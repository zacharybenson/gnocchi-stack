"""Generate gnocchi-stack's graphics as SVG. Usage: python3 gen_assets.py <dumpling.svg> <out_dir>"""
import re
import sys
from html import escape
from pathlib import Path

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)

raw = src.read_text()
inner = raw[raw.index(">", raw.index("<svg")) + 1: raw.rindex("</svg>")]
inner = re.sub(r"<!--.*?-->", "", inner, flags=re.S)

CREAM, BROWN, TOMATO, BASIL = "#FFF6E5", "#3B2A1E", "#D9472B", "#3F8F4F"
SANS = "ui-sans-serif, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
MONO = "ui-monospace, SFMono-Regular, Menlo, Consolas, monospace"
VERDICT = {"BUILD": "#2E8B57", "SHRINK": "#2A7F9E", "NOT_YET": "#C98A12", "NO": "#8A8A8A"}


def dumpling(x, y, size):
    return f'<svg x="{x}" y="{y}" width="{size}" height="{size}" viewBox="0 0 128 128">{inner}</svg>'


def svg(w, h, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            f'width="{w}" height="{h}" viewBox="0 0 {w} {h}">{body}</svg>\n')


# --- icon (square) ---------------------------------------------------------
icon = svg(1024, 1024,
           f'<rect width="1024" height="1024" rx="220" fill="{CREAM}"/>'
           f'<circle cx="512" cy="540" r="380" fill="{TOMATO}" opacity="0.12"/>'
           + dumpling(152, 160, 720))
(out / "icon.svg").write_text(icon)


# --- banner and social card -------------------------------------------------
def card(w, h, title_size, tag_size, sub_size, pad):
    d = int(h * 0.62)
    tx = pad + d + int(pad * 0.6)
    cy = h // 2
    return svg(w, h,
               f'<rect width="{w}" height="{h}" rx="24" fill="{CREAM}"/>'
               f'<circle cx="{pad + d // 2}" cy="{cy + 6}" r="{int(d * 0.52)}" fill="{TOMATO}" opacity="0.12"/>'
               + dumpling(pad, cy - d // 2, d)
               + f'<text x="{tx}" y="{cy - int(title_size * 0.35)}" font-family="{SANS}" font-weight="800" '
                 f'font-size="{title_size}" fill="{BROWN}">gnocchi-stack</text>'
                 f'<text x="{tx}" y="{cy + int(tag_size * 0.9)}" font-family="{SANS}" font-weight="600" '
                 f'font-size="{tag_size}" fill="{TOMATO}">Judge first. Build second.</text>'
                 f'<text x="{tx}" y="{cy + int(tag_size * 0.9) + int(sub_size * 1.9)}" font-family="{SANS}" '
                 f'font-size="{sub_size}" fill="{BROWN}" opacity="0.8">'
                 f'Every feature gets a verdict before any code: BUILD · SHRINK · NOT YET · NO</text>')


(out / "banner.svg").write_text(card(1600, 400, 92, 44, 26, 70))
(out / "social.svg").write_text(card(1280, 640, 96, 46, 24, 70))


# --- flow diagram ----------------------------------------------------------
def box(x, y, w, h, label, sub="", fill="#FFFFFF", stroke=BROWN, color=BROWN, bold=True):
    s = (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" stroke="{stroke}" stroke-width="2"/>'
         f'<text x="{x + w / 2}" y="{y + h / 2 + (-4 if sub else 7)}" text-anchor="middle" font-family="{SANS}" '
         f'font-size="20" font-weight="{700 if bold else 500}" fill="{color}">{escape(label)}</text>')
    if sub:
        s += (f'<text x="{x + w / 2}" y="{y + h / 2 + 20}" text-anchor="middle" font-family="{SANS}" '
              f'font-size="14" fill="{color}" opacity="0.85">{escape(sub)}</text>')
    return s


def arrow(x1, y1, x2, y2):
    return (f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{BROWN}" stroke-width="2" '
            f'marker-end="url(#a)"/>')


W, H = 1200, 530
body = [f'<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
        f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{BROWN}"/></marker></defs>',
        f'<rect width="{W}" height="{H}" rx="20" fill="{CREAM}"/>',
        box(30, 200, 170, 70, "Idea or issue", "yours or anyone's"),
        arrow(200, 235, 250, 235),
        box(250, 190, 190, 90, "/judge", "interview → verdict", fill=BROWN, color=CREAM, stroke=BROWN),
        f'<text x="345" y="315" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}">reads TASTE.md</text>',
        f'<text x="345" y="334" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}">and past verdicts</text>']
ys = {"BUILD": 60, "SHRINK": 160, "NOT_YET": 290, "NO": 390}
subs = {"BUILD": "as asked", "SHRINK": "smaller version", "NOT_YET": "revisit when…", "NO": "with a reason"}
for v, y in ys.items():
    body.append(f'<path d="M440,235 C480,235 470,{y + 25} 510,{y + 25}" fill="none" stroke="{BROWN}" '
                f'stroke-width="2" marker-end="url(#a)"/>')
    body.append(box(510, y, 170, 50, v.replace("_", " "), fill=VERDICT[v], stroke=VERDICT[v], color="#FFFFFF"))
    body.append(f'<text x="595" y="{y + 70}" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}">{escape(subs[v])}</text>')
body += [
    f'<text x="600" y="{ys["NO"] + 112}" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}" '
    f'opacity="0.85">NOT YET and NO are posted on the issue and labeled, so the judge remembers them</text>',
    f'<path d="M680,85 C760,85 760,135 800,135" fill="none" stroke="{BROWN}" stroke-width="2" marker-end="url(#a)"/>',
    f'<path d="M680,185 C760,185 760,135 800,135" fill="none" stroke="{BROWN}" stroke-width="2" marker-end="url(#a)"/>',
    box(800, 95, 170, 80, "you approve", "type approve, add label"),
    arrow(970, 135, 1010, 135),
    box(1010, 80, 165, 110, "/build", "PSTACK in a worktree", fill=BROWN, color=CREAM, stroke=BROWN),
    arrow(1092, 190, 1092, 240),
    box(985, 240, 215 - 25, 90, "Draft PR", "checks: fail → pass", fill=VERDICT["BUILD"],
        stroke=VERDICT["BUILD"], color="#FFFFFF"),
    f'<text x="1080" y="352" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}">'
    f'label: checks-passed</text>',
    f'<text x="1080" y="371" text-anchor="middle" font-family="{SANS}" font-size="14" fill="{BROWN}">'
    f'you review and merge</text>',
]
(out / "flow.svg").write_text(svg(W, H, "".join(body)))


# --- animated terminal walkthrough ------------------------------------------
FRAMES = [
    ("Judge an issue", [
        "$ claude",
        "> /gnocchi-stack:judge #2",
        "",
        "Judging #2: Add user accounts",
        "",
        "Where this ends: a verdict (BUILD, SHRINK, NOT_YET or NO).",
        "If we build, you also get a brief: goal, scope, and checks.",
        "",
        "Size: large (touches authentication), so about 8 questions.",
        "",
        "What I already know:",
        '  · TASTE.md: "a one-person tool; no accounts until two people ask"',
        "  · The issue asks for logins and passwords for several people",
    ]),
    ("Multiple choice, with what each answer decides", [
        "Question 1 of 8  ■□□□□□□□          Decides: the GOAL",
        "",
        "Who is this for, and what will they be able to do?",
        "",
        "  A) Nobody yet: one person uses tally today (recommended)",
        "     Points toward NOT_YET or NO. TASTE.md says one-person tool.",
        "  B) A household sharing one log",
        "     A shared file would do it. No passwords needed.",
        "  C) Several unrelated people",
        "     Needs accounts, storage per user, password safety.",
        "",
        "Type a letter, or say it in your own words.",
        "> A",
    ]),
    ("It can say no, with your reason", [
        "→ A. Nobody needs this yet.",
        "",
        "Question 2 of 2  ■■   (skipped 6: the answer settled it)",
        "                                     Decides: the VERDICT",
        "",
        "  A) NO (recommended)",
        '     TASTE.md: "a one-person tool; no accounts until two people ask".',
        "  B) NOT_YET, revisit when a second person asks",
        "  C) Keep going with the full interview",
        "> A",
        "",
        "Verdict: NO  →  .gnocchi/verdicts/2.json",
        "Next: /gnocchi-stack:post-verdict .gnocchi/verdicts/2.json",
    ]),
    ("Posted as you, after you type approve", [
        "> /gnocchi-stack:post-verdict .gnocchi/verdicts/2.json",
        "",
        "NO: Add user accounts",
        "  posts to issue #2, label 'declined'",
        '  reason: TASTE.md: "a one-person tool; no accounts until two',
        '          people ask"',
        "",
        "Type 'approve' to post this as you.",
        "> approve",
        "",
        "posted NO on #2 (label 'declined')",
        "",
        "Next time someone asks for accounts, the judge cites #2.",
    ]),
    ("A feature worth building", [
        "> /gnocchi-stack:judge #1",
        "",
        "Judging #1: Export entries to CSV      Size: small, 5 questions",
        "",
        "Question 4 of 5  ■■■■□          Decides: the CHECKS",
        "",
        "How should we know the export works?",
        "",
        "  A) Run export on tests/sample.json; first line is",
        '     "id,date,amount,note" (recommended)',
        "     Fails today, passes once built: it tests the change.",
        "  B) Check that tally still runs",
        "     Already passes today, so it proves nothing.",
    ]),
    ("Every command is shown before anything runs", [
        "Verdict: BUILD  →  .gnocchi/verdicts/1.json",
        "",
        "> /gnocchi-stack:post-verdict .gnocchi/verdicts/1.json",
        "",
        "BUILD: Export entries to CSV",
        "  posts to issue #1, label 'awaiting-approval'",
        "  goal:   Users can print their entries as CSV.",
        "  check c1 (script, passes when stdout_contains",
        '           "id,date,amount,note"):',
        "      python3 tally.py export tests/sample.json | head -1",
        "",
        "Type 'approve' to post this as you.     > approve",
        "posted BUILD on #1.  Now add the 'approved' label on GitHub.",
    ]),
    ("PSTACK builds it; the checks decide", [
        "> /gnocchi-stack:build #1",
        "",
        "$ gnocchi prepare 1",
        "Base main: running setup and checks before any change...",
        "  c1: fails on base",
        "Worktree: .gnocchi/worktrees/1",
        "",
        "PSTACK feature playbook: trace → shape → implement → verify",
        "  committed: add `export` command",
        "",
        "$ gnocchi finish 1",
        "  c1: passes on the new code",
        "Draft PR: github.com/you/tally/pull/4    Result: checks-passed",
    ]),
    ("A draft PR you review", [
        "Export entries to CSV (#1)                       [Draft] checks-passed",
        "",
        "Closes #1",
        "Goal: Users can print their entries as CSV.",
        "",
        "  | Check | Before (base) | After (this PR) |",
        "  | c1    | fail          | pass            |",
        "",
        "Result: checks-passed. Every check passes on this PR and at least",
        "one failed before it.",
        "",
        "Nothing merges by itself. You review and merge.",
        "",
    ]),
]
SECONDS = 6
total = SECONDS * len(FRAMES)
share = 100 / len(FRAMES)
TW, TH = 920, 420
parts = [f'<style>.f{{opacity:0;animation:show {total}s linear infinite}}'
         f'@keyframes show{{0%{{opacity:1}}{share - 0.4:.2f}%{{opacity:1}}{share:.2f}%{{opacity:0}}100%{{opacity:0}}}}'
         f'.t{{font-family:{MONO};font-size:15px;fill:#F3E9DC;white-space:pre}}'
         f'.c{{font-family:{SANS};font-size:15px;font-weight:700;fill:{TOMATO}}}</style>',
         f'<rect width="{TW}" height="{TH}" rx="14" fill="#2A1F17"/>',
         f'<rect width="{TW}" height="36" rx="14" fill="#3B2A1E"/><rect y="22" width="{TW}" height="14" fill="#3B2A1E"/>',
         '<circle cx="22" cy="18" r="6" fill="#E0645A"/><circle cx="42" cy="18" r="6" fill="#E3B341"/>'
         '<circle cx="62" cy="18" r="6" fill="#5DB36A"/>',
         f'<text x="{TW - 16}" y="23" text-anchor="end" font-family="{SANS}" font-size="12" fill="#F3E9DC" '
         f'opacity="0.6">illustrated walkthrough</text>']
for i, (caption, lines) in enumerate(FRAMES):
    g = [f'<g class="f" style="animation-delay:{i * SECONDS}s">',
         f'<text x="{TW / 2}" y="24" text-anchor="middle" class="c">{escape(caption)}  ({i + 1}/{len(FRAMES)})</text>']
    for j, line in enumerate(lines):
        if line:
            g.append(f'<text x="24" y="{70 + j * 25}" class="t" xml:space="preserve">{escape(line)}</text>')
    g.append("</g>")
    parts.append("".join(g))
(out / "demo.svg").write_text(svg(TW, TH, "".join(parts)))
print("wrote", sorted(p.name for p in out.iterdir()))
