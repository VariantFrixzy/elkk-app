# Elkk Studio privacy policy

Elkk Studio has no accounts of its own, no telemetry and no analytics. The developer receives nothing from your PC.

## Connections it makes

| When | Connects to | What is sent | How to stop it |
| --- | --- | --- | --- |
| When the app starts and once a day, if automatic update checks are on | GitHub | An ordinary web request. A newer version found at start is downloaded and installed. | Settings, General: turn off "Check for new versions automatically" |
| When you press Check for updates or Update | GitHub | An ordinary web request | Do not press it |
| When you go live | The streaming service or server you chose | Your video, audio and stream key | Do not stream |
| When you press Connect Twitch or Connect YouTube | Twitch or Google | You sign in on their page. The app reads your stream key once and then discards the sign-in. | Paste your key by hand instead |
| When you install the export tools | GitHub (FFmpeg build by BtbN) | An ordinary web request | Do not install them |
| When you press Check my PC in Auto settings | speed.cloudflare.com (a speed test) and, if you stream to Twitch, ingest.twitch.tv and the Twitch servers (to find the fastest) | Throw-away test data and ordinary connection attempts. Nothing about you. | Do not open Auto settings |
| When the list of streaming services refreshes | The OBS Project's services list | An ordinary web request | Part of the bundled rtmp-services plugin |

Those services see your IP address, as any website does, and their own privacy policies apply: [GitHub](https://docs.github.com/site-policy/privacy-policies/github-general-privacy-statement), [Twitch](https://www.twitch.tv/p/legal/privacy-notice/), [Google](https://policies.google.com/privacy).

## What stays on your PC

Settings, scenes, clips and recordings. If you use Elkk Launcher, a small file in %APPDATA%\ElkHub tells Studio which profile to use; it never leaves your PC. Your stream key is stored encrypted with Windows (DPAPI).
