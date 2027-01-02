### `sites/netcode`: `cl_cmdrate` minimum is 500, and why (2027-01-02)

KTPCvarChecker 7.54 raises the enforced `cl_cmdrate` floor from 100 to 500. The
netcode page now recommends 500 and explains it: updates per second are
`fps / ceil(fps / cl_cmdrate)`, not `min(fps, cl_cmdrate)` as the page said. The
Technical Guide's range is updated to match.
