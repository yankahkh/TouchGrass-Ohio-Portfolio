# TouchGrass Ohio

A Flask, MySQL, and plain JavaScript hiking website. Visitors can browse Ohio trails, compare them, see trailheads, and use the original recommendation and time-planning tools. Verified members can save trails, make friends, plan hikes, and manage their privacy. Staff can moderate community content. Administrators can manage trails, roles, and site settings.

## Database design

The [MySQL schema](database/schema.sql) uses 23 tables. TrailActivities links trails and activities, while TrailFeatures stores segments and trailheads. Event membership, invitations and moderation records are stored separately. The [Flask API](backend/app.py) serves the [browser interface](frontend/index.html).

This portfolio copy uses four fictional trails and one fictional trailhead for local testing. Do not use them for navigation. No production accounts or local configuration are included. The optional downloader targets Ohio Department of Natural Resources trail records and replaces the sample trail file.

## Run locally on an Apple Silicon Mac

### 1. Unzip and install dependencies

Run these commands in Terminal if you saved the ZIP in Downloads.

```zsh
cd ~/Downloads
unzip TouchGrass-Ohio-Portfolio-main.zip
cd TouchGrass-Ohio-Portfolio-main
brew install python@3.12 mysql@8.4
brew services start mysql@8.4
export PATH="$(brew --prefix mysql@8.4)/bin:$PATH"
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

The Homebrew formula documents the local service and initial root setup. [Homebrew MySQL 8.4 formula](https://formulae.brew.sh/formula/mysql%408.4)

If you already have a MySQL server holding your TouchGrass data, use that server and the matching client. Skip the MySQL install and service-start commands above. Check which server you reached before applying any SQL.

```zsh
mysql -u root -p -e 'SELECT VERSION(); SHOW DATABASES;'
```

On a fresh Homebrew install with no root password yet, press Enter at the password prompt. If a server is running on a nondefault port or remote host, use its host and port with each MySQL command.

### 2. Back up and migrate an existing database

Use this path if `touchgrass_ohio_v2` already contains your trails. The community migration adds tables and can be reapplied. Keep the backup outside the project folder.

```zsh
mysqldump -u root -p --single-transaction --no-tablespaces --set-gtid-purged=OFF \
  --databases touchgrass_ohio_v2 > "$HOME/touchgrass_before_community_$(date +%Y%m%d_%H%M%S).sql"
mysql -u root -p touchgrass_ohio_v2 -e 'SHOW TABLES; SELECT COUNT(*) AS trails FROM Trails;'
mysql -u root -p touchgrass_ohio_v2 < database/migrations/001_community.sql
mysql -u root -p touchgrass_ohio_v2 -e 'SELECT COUNT(*) AS trails FROM Trails; SHOW TABLES;'
```

An older installation with `TrailSegments` and without `TrailFeatures` needs the original one-time migration before the community migration. Run it only for that older layout.

```zsh
mysql -u root -p < database/migrate_for_trailheads.sql
```

### 3. Initialize a fresh database if needed

Skip this step if you migrated an existing database with trail data.

```zsh
mysql -u root -p < database/schema.sql
```

Run the four seed imports after you configure `.env` in the next step. The sample input files stay in `database/`. Seed scripts load in dependency order.

### 4. Configure the database user and environment

Open MySQL as the database administrator.

```zsh
mysql -u root -p
```

Run these SQL statements at the MySQL prompt. MySQL displays the generated database password once. If this application database user already exists, use its password and apply the grants as needed.

```sql
CREATE USER 'touchgrass_app'@'localhost' IDENTIFIED BY RANDOM PASSWORD;
GRANT SELECT, INSERT, UPDATE, DELETE ON touchgrass_ohio_v2.* TO 'touchgrass_app'@'localhost';
EXIT;
```

Create the local configuration once. Generate a secret, then put it on the `SECRET_KEY` line and enter the generated database password on the `MYSQL_PASSWORD` line in `.env`.

```zsh
cp -n .env.example .env
chmod 600 .env
python -c 'import secrets; print(secrets.token_urlsafe(48))'
nano .env
```

Leave `MYSQL_HOST=127.0.0.1`, `MYSQL_PORT=3306`, `COOKIE_SECURE=0` and `PUBLIC_BASE_URL=http://127.0.0.1:5000` for a default local HTTP setup. Set `COOKIE_SECURE=1` and use an HTTPS public base URL for an HTTPS deployment. The configured base URL is used for email verification and reset links.

**Fresh database only.** Import the supplied parks, trails, segments, and trailheads.

```zsh
python backend/import_parks.py
python backend/import_trails_v2.py
python backend/import_segments.py
python backend/import_trailheads.py
```

### 5. Create the first administrator and start the site

```zsh
python -m flask --app backend/app.py create-admin
python backend/app.py
```

The first command prompts for email, username, and a password. It creates a verified administrator via the local CLI and records the bootstrap in the audit log. Open [TouchGrass Ohio](http://127.0.0.1:5000/) for the explorer or [Admin Dashboard](http://127.0.0.1:5000/community/admin) to sign in as staff. Registration creates member accounts. Existing administrators assign additional roles in the Users tab. A second verified administrator is required to change the administrator email or transfer the role. To step down, have the other administrator change your role before deleting your account.

On a later visit to the project, run `source .venv/bin/activate` and `python backend/app.py` from the extracted directory.

## Email and reminders

Add your provider's values to `.env` and restart Flask. Use a sender address authorized by the provider and its SMTP credentials. For implicit TLS use `SMTP_SSL=1` and the provider's TLS port, commonly 465. For STARTTLS use `SMTP_SSL=0` and the provider's submission port, commonly 587.

```dotenv
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_SSL=0
SMTP_FROM=trails@example.com
SMTP_USER=trails@example.com
SMTP_PASSWORD=replace_with_smtp_credential
PUBLIC_BASE_URL=http://127.0.0.1:5000
```

Verification links expire after 24 hours and password reset links after 45 minutes. Links are single use. Password resets invalidate existing sessions. For local development without SMTP, register an account in the browser and have the database operator manually verify the test address.

```zsh
python -m flask --app backend/app.py verify-user hiker@example.com
```

In-app notifications continue working without SMTP. Members can opt in to generic email alerts in Privacy Settings. Run the reminders command periodically, for example hourly via a local scheduler, to create one reminder per eligible recipient and scheduled start time within 24 hours. Run rate-limit cleanup periodically to remove expired buckets.

```zsh
python -m flask --app backend/app.py send-reminders
python -m flask --app backend/app.py prune-rate-limits
```

## Community behavior

- **Friends and privacy.** Requests require acceptance. Profiles default to discoverable by username to signed-in verified members. Choose who can see the profile and which optional fields are shared. Age, sex, occupation, and exact location are optional. Your account email appears in your own settings and in the administrator account management view.
- **Favorites and recommendations.** Hearts appear on the explorer, trail details, planning results, and community trail cards. Saved trails belong to the account. Recommendations reuse the original trail catalog and similarity logic, with added preferences, favorites, viewed trails, completed hikes, and friends' opt-in favorites. Use My Profile to set preferences and Privacy Settings to turn off view history. Nearby results use coarse, opt-in browser location without storing it and estimate straight-line distance from park coordinates or mapped trailheads.
- **Hiking feed.** Community-public hikes can be viewed by verified members. Friends-only events require an accepted friendship with the organizer on listing, details, cover, and participation requests. Exact meeting details and participant instructions are visible to the organizer and accepted participants. Keep that information in the dedicated fields. Cover photos are uploaded from the published hike's details page. The optional limit counts guests, excluding the organizer. A confirmed booking can hold a spot when its owner temporarily loses visibility, such as during account suspension.
- **Administration.** Moderators can review reports and moderate community activity. Administrators can manage roles, catalog records, and site settings. Private event content is only available to staff through its report review, which is logged. Trail archival retains trail IDs and relationships to existing events and saved records. For additional trails, the dashboard accepts a JSON array of up to 250 records. Each record needs `trail_name`, `park_id` and positive `length_miles`, with optional `category`, `image_url` (HTTPS), `featured`, and `archived`.
- **Implementation.** Flask uses parameterized MySQL queries, signed HTTP-only sessions with server-side invalidation, CSRF tokens on community mutations, a database-backed request limiter, scrypt password hashes, expiring hashed tokens, and bounded raster image decoding and re-encoding. User-controlled strings render as text. The existing legacy trail-management URLs now require an administrator session and CSRF protection. Legacy delete requests archive trail records.

## Tests

Run the original planning tests and the new tests from the project directory.

```zsh
python backend/test_advanced.py
python backend/test_community.py
```

Enable integration tests with test server credentials. The integration suite creates and drops a uniquely named `touchgrass_test_*` database. Use a development database server and a test account allowed to create and drop test schemas. The tests leave the application schema untouched.

```zsh
read -rs 'MYSQL_TEST_PASSWORD?MySQL test account password: '
echo
export MYSQL_TEST_PASSWORD
TOUCHGRASS_TEST_DB=1 MYSQL_TEST_HOST=127.0.0.1 MYSQL_TEST_PORT=3306 \
  MYSQL_TEST_USER=root python backend/test_community.py
unset MYSQL_TEST_PASSWORD
```

See [backend/test_community.py](backend/test_community.py) for the results from the packaged version.

## Known limits

- Elevation gain is absent from the supplied ODNR records and is not displayed or used in ranking. Some parks lack suitable coordinates. Trail distances and difficulty reflect available catalog records.
- Personalization is content-based. It does not implement collaborative filtering, driving directions, or exact trailhead proximity. Full events reject further registrations rather than maintaining a waitlist.
- Hikes use the browser's local date and time and are stored in UTC. The feed is paginated. Friend invitations list the first page of friends, and profile summaries show a bounded subset of hikes and favorites.
- Reminders need a scheduler. SMTP is synchronous with bounded connection timeouts and no delivery retry queue. External email delivery depends on provider setup.
- Flask's built-in server is for local development. A public deployment still needs an HTTPS reverse proxy, production WSGI server, configured SMTP, backups, and deployment-specific testing. The fixed-window limiter uses the connecting IP. Configure a trusted proxy integration before relying on it behind a reverse proxy.

