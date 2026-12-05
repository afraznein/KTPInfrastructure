### MMR weekly: a failed run says so, and the report read no longer times out (2026-12-04)

- A failed run now comments on the open `mmr` issue (or opens one) naming the
  step that failed and linking the log. Before, only GitHub's e-mail to the last
  editor said anything, and `mmr-ratings` simply stopped moving.
- The 2026-11-30 scheduled run failed on PostgREST's statement timeout
  (HTTP 500, 57014) reading `match_report` for every bound match in one request.
  The read now goes a few matches per request.
