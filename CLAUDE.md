# Treks and the City — Instructions for Claude

## End every response with a TL;DR

Keep it as short as possible — skip any section that has nothing to report.

```
## TL;DR
**What changed:** <one line, or a short list if more than one thing>
**How to test:** <the page(s) to open, as links>
**To do:** <anything I need to approve or change>
```

- Omit "How to test" entirely when there's nothing to test.
- Omit "To do" entirely when there's nothing to approve or change.
- "What changed" is the only section that's always present.

## Git: always push after committing or merging

Whenever you commit, and whenever you merge a branch into `main`, push
immediately afterward (`git push origin <branch>`) — don't leave local
commits sitting unpushed and don't wait to be asked separately. Pushing
is part of finishing the commit/merge, not a distinct step that needs its
own go-ahead.

## Brand colors only

The app's palette is fixed to these six colors. Never introduce a new color —
reuse one of these (they're already defined as CSS variables in
`static/css/variables.css`).

| Color | Hex | Use |
|---|---|---|
| Brand orange | `#FFA500` | |
| Brand green | `#8BB42D` | |
| Brand blue | `#0273BE` | |
| Brand fuscia | `#E90555` | |
| Text | `#333` | Body text (dark gray) |
| Border | `#DEDEDE` | Elegant borders around layout containers and charts |
