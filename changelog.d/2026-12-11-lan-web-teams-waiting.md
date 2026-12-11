### `lan-web`: /teams lists teams waiting for approval (2026-12-11)

- `/teams` has a "Waiting for approval" section below the approved teams: each registration staff
  have not approved yet, with its name, tag and player count only. No roster, no link to a team
  page, nothing from staff. Each card is dashed and marked "Not confirmed".
- A team staff sent back stays off the list until it is approved again; a withdrawn team is gone.
- The page heading now counts only listed teams as confirmed places ("2 of 12 places confirmed,
  1 waiting for approval, 9 left."). Places left still subtract every registered team, because a
  waiting team holds a place under the cap. The home page feed (`/api/home`) is unchanged.
