### sites: the WSDoD static pages share lan-web's header labels and keep every link on a phone (2026-12-05)

- `design/prototype.html`: the brand "WSDoD — World Series of DoD" links to `/`. The Philly 2027 nav reads
  Home · Register · Free agents · Teams · News · Rules, then Staff for staff accounts, the same labels and
  order as lan-web's header. The in-page Event and Venues links are gone from it; the hero buttons and the
  page itself still reach them.
- Every edition page gets "Sign in with Discord" in the header, returning to the page and section the
  visitor was on, and a sign-out that returns there too. Staff (`/admin`) now shows on every edition for
  staff accounts.
- Phones: the nav links move to their own row and scroll sideways instead of being hidden, which brings
  back every section link on `/2026/` and `/2025/`. The brand no longer touches the screen edge
  (`padding-block` instead of `padding`). The Support KTP pill hides on phones and the "part of KTP" pill
  is gone from the nav; the footer carries both.
- The footer is the shared three parts: what this is, elsewhere (KTP league, WSDoD Discord, Feedback,
  KTP), Support KTP. Its headings are `<h2>`, so the page no longer jumps from `<h2>` to `<h4>`.
- The 2027 hero buttons read "Teams" and "News", the names those pages carry in the nav.
- `build_site.py`: each edition page drops the other editions' nav links and masthead from its markup,
  and a data-rendered edition's name is baked in as the page's `<h1>`, so every page has exactly one
  heading before any script runs. The header's sign-in link is baked with the page's own path.
- `tests/test_build_site.py`: one edition per header, one `<h1>` per page, sign-in returns to the page,
  and the 2027 labels in order.
