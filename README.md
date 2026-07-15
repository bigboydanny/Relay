# Relay

Relay is a Discord bot that uses natural language instead of slash commands or prefixes. Mention the bot and describe what you want in plain English. It determines whether you're asking it to perform a server action or simply responding as a chatbot.

Users with the required permissions can manage their server through normal conversation. Everyone else can chat with the bot without being able to trigger moderation or administrative actions.

## Requirements

* Python 3.10 or newer (3.11 recommended)
* A Discord bot token
* A Groq API key

## Setup

### 1. Install Python

Download Python 3.11 (recommended) or any version newer than 3.10 from https://www.python.org/downloads/.

During installation, enable **Add Python to PATH**, then click **Install Now**.

### 2. Create a Discord Bot

1. Open the **Discord Developer Portal**: https://discord.com/developers/applications
2. Click **New Application**.
3. Give the application a name.
4. Open the **Bot** tab.
5. Click **Add Bot**.
6. Under **Privileged Gateway Intents**, enable:

   * **Message Content Intent**
   * **Server Members Intent**
7. Click **Reset Token** (or **Copy Token**) and save the token.

This token will be used as `bot_token` in `config.json`.

### 3. Invite the Bot

1. Open **OAuth2 → URL Generator**.
2. Select the **bot** scope.
3. Grant the permissions Relay requires. **Administrator** is recommended if you want Relay to perform all supported actions.
4. Open the generated URL and invite the bot to your server.

### 4. Create a Groq API Key

1. Go to https://console.groq.com/.
2. Sign in or create an account.
3. Open **API Keys**.
4. Click **Create API Key**.
5. Copy the generated key.

This key will be used as `groq_api_key` in `config.json`.

### 5. Place the Project Files

Place the following files in the same directory:

* `bot.py`
* `config.json`
* `requirements.txt`
* `launch.bat`

### 6. Run the Bot

Run `launch.bat`.

On the first launch it installs the required dependencies. If `config.json` has not been configured yet, the bot will prompt you to fill it in.

### 7. Edit `config.json`

```json
{
  "bot_token": "your bot token",
  "groq_api_key": "your groq api key",
  "groq_model": "llama-3.3-70b-versatile",
  "owner_ids": [your discord user id],
  "mod_role_id": 0,
  "admin_role_id": 0,
  "modlog_channel_id": 0,
  "chat_temperature": 0.85,
  "action_temperature": 0.1,
  "automod_enabled": false,
  "automod_ignore_channels": [],
  "automod_max_action": "timeout",
  "automod_timeout_minutes": 10,
  "automod_log_only": true,
  "base_prompt": "..."
}
```

### Configuration

| Setting                   | Description                                                                                                 |
| ------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `bot_token`               | Discord bot token. Enable **Message Content Intent** and **Server Members Intent** in the Developer Portal. |
| `groq_api_key`            | API key used for natural language processing.                                                               |
| `groq_model`              | Model used for both conversation and action parsing.                                                        |
| `owner_ids`               | Discord user IDs with unrestricted access to every action.                                                  |
| `mod_role_id`             | Role ID considered a moderator.                                                                             |
| `admin_role_id`           | Role ID considered an administrator.                                                                        |
| `modlog_channel_id`       | Channel where moderation actions are logged. Set to `0` to disable logging.                                 |
| `chat_temperature`        | Sampling temperature for normal conversation.                                                               |
| `action_temperature`      | Sampling temperature for action parsing. Lower values improve consistency.                                  |
| `automod_enabled`         | Enables AI-powered moderation.                                                                              |
| `automod_ignore_channels` | Channels excluded from automatic moderation.                                                                |
| `automod_max_action`      | Maximum action automoderation is allowed to perform.                                                        |
| `automod_timeout_minutes` | Timeout duration used when automoderation selects a timeout.                                                |
| `automod_log_only`        | Logs moderation decisions without executing them.                                                           |
| `base_prompt`             | Default prompt used for conversational responses.                                                           |

Moderators and administrators are excluded from automatic moderation.

### 8. Start Relay

Run `launch.bat` again. The bot will connect to Discord and begin listening for mentions.

## Usage

Mention the bot and describe what you want.

Examples:

* `@Relay mute this user for spamming`
* `@Relay lock this channel`
* `@Relay delete the last 50 messages`
* `@Relay ban @User for posting malware`
* `@Relay create a category called Games with voice and text channels`
* `@Relay give @User the Moderator role`
* `@Relay rename #general to #chat`
* `@Relay show the last 20 audit log entries`

Requests can contain multiple actions. Relay will execute each supported action in order.

If no server action is detected, Relay responds as a conversational AI.

The complete list of supported actions is defined in `ACTION_PROMPT` near the top of `bot.py`.

## Notes

* Moderation history is stored in memory and is cleared when the bot restarts.
* Scheduled actions are also stored in memory and will not survive a restart.
* When automatic moderation is enabled, each eligible message results in an additional Groq request.
* Runtime errors and diagnostics are printed to the console opened by `launch.bat`.
