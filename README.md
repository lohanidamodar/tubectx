# tubectx

Upload to several YouTube channels from one command line. Each channel gets its own *context*: a name, a sign-in and default settings. It is made for people and for AI agents.

    tubectx context add cooking          # sign in once per channel
    tubectx context add travel
    tubectx upload pasta.json -c cooking # private, with subtitles, playlists and thumbnail
    tubectx publish pasta.json -c cooking

- **Right channel, every time.** Every command checks that the sign-in belongs to the context's channel before it changes anything. A video file can name the only channels it may go to.
- **Private first.** Uploads are always private. Publishing and scheduling are separate commands that ask for a yes.
- **No double uploads.** The video ID is saved in the video file as soon as the upload ends, and the channel's newest 50 uploads are checked for the same title first.
- **Translations.** Subtitles in any number of languages, and translated titles and descriptions.
- **Re-runnable.** `tubectx sync` sends only what changed, or finishes what failed. It keeps settings that YouTube's API would otherwise reset.
- **Agent friendly.** `--json` on every command, stable error codes, a next step with each error, and `--dry-run`. Tell your agent to start with `tubectx guide`.

## Install

**Windows**, in PowerShell:

    irm https://raw.githubusercontent.com/lohanidamodar/tubectx/main/install.ps1 | iex

**macOS and Linux**:

    curl -fsSL https://raw.githubusercontent.com/lohanidamodar/tubectx/main/install.sh | sh

**With Python** 3.10 or newer:

    pipx install git+https://github.com/lohanidamodar/tubectx

The first two download one ready-made program and check its checksum. Run them again to update. You can also take the program from the [releases page](https://github.com/lohanidamodar/tubectx/releases/latest). It is not code-signed, so Windows or macOS may warn about it when you download it in a browser.

## Set up Google access

tubectx ships without Google credentials, because [YouTube's developer policies](https://developers.google.com/youtube/terms/developer-policies) don't allow them in open source projects. You make your own, once:

1. Create a project in the [Google Cloud console](https://console.cloud.google.com/) and enable **YouTube Data API v3**.
2. Set up the consent screen and choose a user type. This can't be switched later between Personal and the others.
   - **External**: works with every kind of channel. While its status is "Testing", **every sign-in stops working after 7 days**, so move it to "In production" before you sign in. Until Google verifies the app, people see an "unverified app" warning and at most 100 users can sign in.
   - **Personal**: no verification and no 7-day limit, but only the Google account that made the project can sign in. In our test it refused a channel that the account manages, with `Error 403: client_user_mismatch`. Such channels, often called brand accounts, sign in as an account of their own. Choose it only if your channel is the Google account's own.

   See [Google's page on user types](https://support.google.com/cloud/answer/15549945).
3. Create an OAuth client of type **Desktop app** and download its JSON file.
4. Save it in tubectx, then link a channel:

       tubectx client add ~/Downloads/client_secret_….json
       tubectx context add my-channel

The browser opens. Pick the channel and allow access. tubectx asks for one permission, `youtube.force-ssl`, which covers uploads, edits, playlists, thumbnails and subtitles.

If your channels belong to different Google accounts, each can use its own client:

    tubectx client add other.json --name other
    tubectx context add second-channel --client other

## Upload a video

    tubectx init film.json     # an empty video file to fill in
    tubectx validate film.json
    tubectx upload film.json --dry-run
    tubectx upload film.json

```json
{
  "context": "my-channel",
  "video": "film.mp4",
  "thumbnail": "thumbnail.jpg",
  "title": "नेपालका घर",
  "description": "…",
  "tags": ["Nepal"],
  "language": "ne",
  "category": "27",
  "localizations": {
    "en": { "title": "Houses of Nepal", "description": "…" }
  },
  "captions": { "ne": "film.ne.srt", "en": "film.en.srt" },
  "playlists": [],
  "madeForKids": true,
  "aiContent": false,
  "paidPromotion": false
}
```

The last three are your declarations to YouTube, so they have no built-in answer. All fields and error codes are in the [guide](src/tubectx/guide.md).

Set what a channel's videos have in common once:

    tubectx context set my-channel language=ne category=27 'tags=["Nepal"]'

## Commands

| Command | What it does |
|---|---|
| `context add`, `list`, `use`, `set`, `check`, `remove` | Link channels and switch between them |
| `login` | Sign in again to a linked channel |
| `client add`, `list` | Manage Google OAuth clients |
| `init`, `validate` | Make and check a video file, offline |
| `upload` | Upload as private, then set subtitles, playlists and thumbnail |
| `sync` | Send what changed, or finish an incomplete upload |
| `publish`, `schedule`, `unpublish` | Change who can see it |
| `link` | Connect a video file to a video already on YouTube |
| `show`, `videos`, `playlists` | Read from YouTube |

The channel is chosen in this order: `--context`, `"context"` in the video file, the `TUBECTX_CONTEXT` variable, then the one from `context use`.

## Where sign-ins are kept

In `~/.config/tubectx`, or `%USERPROFILE%\.tubectx` on Windows. Set `TUBECTX_HOME` to use another folder. They are plain files that give full access to your channels, so never share them or commit them.

## Limits

- The YouTube API can't add extra audio tracks. Add those in YouTube Studio.
- Google gives each project a [daily quota](https://developers.google.com/youtube/v3/determine_quota_cost), shared by all channels that use its client.

## Develop

    python -m venv .venv && . .venv/bin/activate
    pip install -e . --group dev
    pytest
    ruff check .

The tests use an in-memory YouTube and never touch the network.

To build the program yourself: `pip install pyinstaller && pyinstaller packaging/tubectx.spec`.

### Release

1. Change the version in `pyproject.toml`, `src/tubectx/__init__.py` and `npm/package.json`.
2. Push a tag such as `v0.2.0`. The release workflow tests, builds and checks the programs, and publishes them on GitHub and npm.

npm needs one manual start, because a package must exist before npm can trust a workflow to publish it. After the first GitHub release, its owner runs:

    npm login
    npm publish https://github.com/lohanidamodar/tubectx/releases/download/v0.1.1/tubectx-npm.tgz
    npm trust github tubectx --repo lohanidamodar/tubectx --file release.yml --allow-publish

npm drops that trust if no release uses it within 2 days; then run the last command again just before the next release.

## License

[MIT](LICENSE). tubectx is not made or endorsed by YouTube or Google.
