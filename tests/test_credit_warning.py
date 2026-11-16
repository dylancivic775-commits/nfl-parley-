from nflbet import cli


def test_warns_below_threshold_and_on_refusal(cfg, monkeypatch, capsys):
    sent = []
    monkeypatch.setenv("DISCORD_WEBHOOK", "https://example.invalid/hook")
    import nfl_parlay_bot
    monkeypatch.setattr(nfl_parlay_bot, "send_webhook", lambda url, text: sent.append(text))
    cli.warn_credits(cfg, 400)
    assert sent == []
    cli.warn_credits(cfg, 149)
    assert len(sent) == 1 and "credits low: 149 left" in sent[0]
    cli.warn_credits(cfg, None, "credit reserve reached")
    assert len(sent) == 2 and "Pull refused" in sent[1]
