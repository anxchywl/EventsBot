# Renaming favourites to Going in Telegram

NUmer, the bot and the Mini App already share one list (`favorites` in the database). Only the
words differ: NUmer says Going, the Mini App says Favorites. This is what to change when the Mini App
gets the same name. The list itself, the API and the database need no change.

## Words

| Now | English | Russian | Kazakh |
|-----|---------|---------|--------|
| Favorites, Избранное, Таңдаулылар | Going | Пойду | Барамын |
| No favourite events | Nothing planned | Пока ничего | Әзірге ештеңе жоқ |
| Show my favorites to friends | Show friends where I am going | Показывать друзьям, куда я пойду | Достарға қайда баратынымды көрсету |

The Kazakh words need a native speaker's check.

## Mini App, `frontend/static/`

| File | What |
|------|------|
| `js/i18n.js` | the keys `favorites`, `emptyFavorites`, `showFavoritesToFriendsLabel` in all three languages |
| `js/views/event.js` | the star button `favorite-toggle`: a Going button, and `aria-label="Favorite"` is English for everybody, take it from `i18n.js` |
| `js/components/events.js` | the star on a row (`event-row-favorite-sticker`) and the button that removes one (`favorite-remove-button`) |
| `js/views/calendar.js` | `★` and `☆` on a card, and the reminder made together with a favourite (`createReminder`) |
| `js/views/menu.js` | the star filter chip `favorite-filter-chip` |
| `js/views/ratings.js` | the privacy switch, words only |
| `js/router.js` | the route `#favorites` stays, old links use it. `fav=1` in the address stays too |
| `styles.css` | the star styles, when the star goes |

Raise the `?v=` value of the changed scripts, phones keep the old ones otherwise.

## Bot, `backend/`

`app/handlers/events.py` ("Added to favorites!", "Your Favorite Events", `/favorites`) and
`app/handlers/user_events.py` (the "Favorites" button and list) hold the old words, but neither router
is registered in `app/main.py`, so nobody sees them. Change the words when a router comes back, or
delete the files.

## Keep as it is

- the table `favorites`, `/api/events/{token}/favorite`, `favorite_only`, `is_favorite`,
  `favorite_changed` and `show_favorites_to_friends`: open Mini Apps use these names.

## Check before the change

- A person who chose reminders from NUmer and sets a reminder in the Mini App gets both. Either hide the
  Mini App reminder for them or say so there.
