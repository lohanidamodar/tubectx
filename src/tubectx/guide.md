# tubectx guide for AI agents

tubectx uploads videos to one or more YouTube channels. Each linked channel is a *context*: a name, one channel, one saved sign-in and some default settings.

## Rules

1. **Pass `--json` on every command.** stdout is then one JSON object with `ok`; progress goes to stderr. Setting `TUBECTX_JSON=1` does the same.
2. **Name the channel.** Put `"context"` in the video file or pass `--context NAME`. Don't rely on the current context: another process may change it with `context use`.
3. **`publish`, `schedule`, `unpublish` and `context remove` need the owner's yes.** Without `--yes` they stop with `confirmation_needed`. Ask the owner about this video, and add `--yes` only after a clear answer. Permission to upload is not permission to publish.
4. **Never answer `madeForKids`, `aiContent` or `paidPromotion` yourself.** They are the owner's declarations to YouTube. Ask if they are missing.
5. **Never upload twice.** If an upload fails or is interrupted, follow the error's `hint`. `sync` finishes an incomplete upload.
6. **Never open, print or copy the files in tubectx's private folder.** They give full access to the channels.
7. **Signing in needs a person.** On `sign_in_needed`, tell them the command in `hint`. Don't retry.

## Usual order

    tubectx context list --json
    tubectx init film.json --context my-channel --json   # then fill it in
    tubectx validate film.json --json
    tubectx upload film.json --dry-run --json
    tubectx upload film.json --json                      # private; can take many minutes
    tubectx show film.json --json
    tubectx publish film.json --yes --json               # only after the owner's yes
    tubectx schedule film.json --at 2027-01-16T19:00:00+05:45 --yes --json

Run `upload` in the background if your shell has a time limit. After editing the video file, or a caption or thumbnail file, run `tubectx sync film.json`: it sends only what changed.

In `show`, `definition` is `hd` once YouTube has an HD version. Just after an upload it can still be `sd`.

## The video file

File paths are relative to the video file.

| Field | Meaning |
|---|---|
| `video`, `title`, `description` | Required |
| `madeForKids`, `aiContent`, `paidPromotion` | Required, `true` or `false`, answered by the owner. `aiContent` means realistic altered or synthetic content |
| `context` | A context name, or a list to send the video to several channels |
| `thumbnail` | Image file |
| `tags`, `category`, `language` | `category` is YouTube's number, e.g. `"27"` for Education. `language` is the main title's and audio's language, e.g. `"ne"` |
| `localizations` | `{"en": {"title": "...", "description": "..."}}`; needs `language` |
| `captions` | `{"ne": "film.ne.srt", "en": "film.en.srt"}` |
| `playlists` | Playlist IDs, from `tubectx playlists` |
| `publishAt` | The time `schedule` uses when `--at` is not given. It needs a time zone. `upload` never schedules |
| `license`, `embeddable`, `publicStatsViewable`, `notifySubscribers` | Optional |

tubectx writes `uploads` into the file, with the video ID for each channel. Keep it: it is what prevents a second upload.

## Exit codes

| Exit | `error.code` | What to do |
|---|---|---|
| 0 | | Done |
| 1 | `error` | Read the message |
| 2 | `usage` | Fix the command |
| 3 | `sign_in_needed`, `wrong_channel` | A person must sign in |
| 4 | `invalid_file` | Fix everything in `problems` |
| 5 | `quota_exceeded`, `upload_limit` | Wait, then run it again |
| 6 | `confirmation_needed` | Ask the owner |
| 7 | `already_uploaded`, `possible_duplicate`, `not_uploaded`, `not_found` | Follow `hint` |
| 8 | `incomplete` | The video is up, but a step is missing. Run `sync` |
| 9 | `network` | Run it again |

Commands that contact YouTube return `results`, with one entry per channel. Each has its own `ok`, and `error` if it failed. The exit code is that of the first failure. Wrong arguments print plain usage text on stderr and exit with 2.

## Limits

- YouTube's API can't add extra audio tracks. Add those in YouTube Studio.
- By default a Google project has 100 uploads a day, and 10,000 units a day for everything else. A new caption file costs 400 units, a replaced one 450, and most other changes 50.
