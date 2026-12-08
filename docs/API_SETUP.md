# Photo inspection and Google Calendar

These features can be enabled independently. Use the VS Code PowerShell terminal in the project folder containing `app.py`. Stop the running server with Ctrl+C before changing its settings, then restart it from that terminal.

## 1. Enable photo inspection

For a local demo, generate a private key and start the app in the same terminal.

```powershell
$env:RAILRECHECK_API_KEY = python -c "import secrets; print(secrets.token_urlsafe(32))"
.\.venv\Scripts\python.exe app.py
```

To test from a second PowerShell terminal, paste the following commands. The first line asks for the same key. To see that key locally, use `$env:RAILRECHECK_API_KEY` in the original terminal before starting the server. Use HTTPS when calling a hosted instance. Keep the key on the calling server or in your terminal.

```powershell
$key = Read-Host 'Photo API key'
$photo = Read-Host 'Full path to a JPG, PNG or WebP photo'
curl.exe --fail-with-body -H "Authorization: Bearer $key" -F "image=@$photo" http://127.0.0.1:5050/api/inspections/photo
```

The endpoint runs the Inspection desk models once per request. It processes one image up to 9 MiB and 24 megapixels and returns JSON without creating a saved check.

| JSON field | Meaning |
| --- | --- |
| `image.width`, `image.height` | The processed image dimensions after orientation correction and resizing |
| `boxes` | Numbered regions with detector class ID, confidence from 0 to 1 and a box |
| `box.x, y, w, h` | Left edge, top edge, width and height as fractions of the processed image |
| `surface` | Estimated railhead surface grade from 0 to 7 and its description, or `grade: null` and the reason the view could not be graded |
| `alignment` | `flagged` with a region for a possible gap, bend or sideways shift, `unflagged`, or `inconclusive` with a reason |

A confidence value describes a detection. Use the separate surface grade to report visible surface condition. A grade of zero is a valid prediction. An empty list of boxes means the detector returned zero areas at its configured threshold.

| HTTP status | Meaning |
| --- | --- |
| 200 | Scan completed |
| 400 | Missing, unreadable or unsupported image |
| 401 | Missing or incorrect API key |
| 413 | File or request exceeds the size limit |
| 415 | Request must use multipart/form-data |
| 503 | Read the JSON error for missing API configuration or unavailable inference files |

## 2. Connect Google Calendar

1. In Google Cloud Console, choose or create a project. Open **APIs & Services → Library**, search for **Google Calendar API**, and enable it. [Google Calendar API](https://console.cloud.google.com/apis/library/calendar-json.googleapis.com)
2. In **Google Auth Platform**, configure Branding and Audience. For an external app in Testing, add the Google accounts you will demonstrate with as test users. Under Data Access, add the scope `https://www.googleapis.com/auth/calendar.events.owned`. [Google Auth Platform](https://console.cloud.google.com/auth/overview)
3. Under **Clients**, create an OAuth client of type **Web application**. Add the following exact **Authorized redirect URI** for local development, then save it. [OAuth web application setup](https://developers.google.com/identity/protocols/oauth2/web-server)

   ```text
   http://127.0.0.1:5050/integrations/google/calendar/callback
   ```

4. In your project terminal, set these values using your web application's credentials. For local testing, generate the session secret once per terminal. Keep the same secret across restarts and workers on a hosted service. A changed secret invalidates existing sign-in sessions and changes the event identifiers used for duplicate protection.

   ```powershell
   $env:GOOGLE_CLIENT_ID = Read-Host 'Google OAuth client ID'
   $env:GOOGLE_CLIENT_SECRET = Read-Host 'Google OAuth client secret'
   $env:GOOGLE_CALENDAR_REDIRECT_URI = 'http://127.0.0.1:5050/integrations/google/calendar/callback'
   $env:RAILRECHECK_SECRET = python -c "import secrets; print(secrets.token_hex(32))"
   .\.venv\Scripts\python.exe app.py
   ```

5. Open **http://127.0.0.1:5050** using the same host as the callback. Open **Saved visits**, mark a finding **Follow-up needed**, and save the record. Select **Schedule follow-up**, choose a future date and time in IST, then **Add to my Google Calendar**. Choose the Google account that should receive the reminder and allow calendar access.
6. Look for **RailReCheck follow-up · Record …** in the selected account's primary calendar. It lasts 30 minutes, includes the visit number and meeting point or track marker, and requests a pop-up reminder 30 minutes before the event. The app confirms only after Google acknowledges the event. It uses a one-time authorization for each scheduling action and discards the access token afterward. To update or remove the calendar event, open it in Google Calendar. [Google Calendar event creation](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)

**If Google shows a redirect mismatch**, compare the scheme, hostname, port and callback path with the Google Cloud entry. If your session expires, start again from the same browser. Retrying the same finding at the same time in the same calendar reuses the event identifier.

## Hosted settings

Set `RAILRECHECK_API_KEY`, `RAILRECHECK_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `GOOGLE_CALENDAR_REDIRECT_URI` in your service's environment. Register the public HTTPS callback in Google Cloud and use it in the server setting. For example, a service at `https://your-service.onrender.com` uses `https://your-service.onrender.com/integrations/google/calendar/callback`. Store the existing SQLite database on persistent storage if you want visits to survive deployment. Deploy the model weights as actual files. An LFS pointer in place of an ONNX file cannot run inference.

## Verify from VS Code

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_integrations.py -v
```

Run the checks from the project root with the project's existing models and photo archive. These tests scan real archive images, validate API errors, and exercise Google authorization, event creation, cancellation and retries using simulated Google responses. Sign in with your own Google account to verify one live event.
