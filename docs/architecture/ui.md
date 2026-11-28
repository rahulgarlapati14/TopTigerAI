# UI

The Safari interface lives in `static/`. It creates a session, uploads a clip, polls for progress, displays the filming suggestion and pose observations, and lets the user delete the session. The optional SwiftUI client in `ios/` calls the same API.

Use the [iPhone cloud pilot guide](../ios-cloud-pilot.md) for HTTPS access and Home Screen setup. The browser and native client both accept clips up to 60 seconds and 25 MB.
