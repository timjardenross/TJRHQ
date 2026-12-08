# Recovery Officer — recovery status and message builders

D-055 WP3. Recovery pulse status and the reminder/summary message builders.

## Existing bots

| Bot | Username | Role |
|-----|----------|------|
| Starship Endeavour | @starship_endeavour_bot | Primary crew bot |
| XO | @Starship_endeavour_xO_bot | Executive Officer |
| Chief Engineer | @Starship_ChiefEngineer_bot | Engineering |

## Status

The scheduled dispatch path (`run_dispatch_check`, de-dup ledger, standalone Telegram sender, core_events publish) was retired
on 2026-08-13 and removed on 8 Dec 2026 (no caller). What remains is the status model and the message builders, used by the XO
bot. Automated recovery messages come from platform-runtime's human_systems_scheduler.

Add a `/recovery` command handler:

```python
@bot.message_handler(commands=['recovery'])
def handle_recovery_command(message):
    from telegram_bots.recovery_officer.engagement_dispatcher import (
        get_recovery_status, build_daily_summary, build_pulse_reminder
    )
    status = get_recovery_status()
    if status.next_suggested_pulse:
        bot.reply_to(message, build_pulse_reminder(status), parse_mode='Markdown')
    else:
        bot.reply_to(message, build_daily_summary(status), parse_mode='Markdown')
```

## Environment variables

```
SUPABASE_URL=https://cjvrpjwewsrumnbdydgg.supabase.co
SUPABASE_KEY=<anon-key>
```

## Standalone test

```bash
cd /path/to/USSTJROS
python -m telegram_bots.recovery_officer.engagement_dispatcher
```
