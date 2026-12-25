from backend import main


def test_ttd_sync_updates_mapping():
    env_items = {
        "EMBY_HOST": "http://embyserver:8096",
        "EMBY_API_KEY": "emby-key",
        "ENV_115_COOKIES": "UID=1; CID=2",
        "ENV_TG_API_ID": "123",
        "ENV_TG_API_HASH": "hash",
    }
    tmdb_cfg = {"config": {"api_key": "tmdb-key", "api_base_url": "https://api.themoviedb.org/3",
                           "image_base_url": "https://image.tmdb.org/t/p"}}
    users = [{"UserId": "u1", "UserName": "a"}, {"UserId": "u2", "UserName": "b"}]
    updates, synced = main.ttd_sync_updates(env_items, tmdb_cfg, users, {"ENV_EMBY_USER_ID": "u2"})
    assert updates["ENV_TMDB_API_KEY"] == "tmdb-key"
    assert updates["EMBY_HOST"] == "http://embyserver:8096"
    assert updates["ENV_EMBY_USER_ID"] == "u2"  # 现有用户在列表里就保留
    assert updates["ENV_115_COOKIES"] == "UID=1; CID=2"
    assert updates["ENV_TG_API_ID"] == "123"
    assert synced == ["TMDB", "Emby", "115 Cookie", "TG API"]


def test_ttd_sync_updates_skips_empty_and_fallbacks():
    env_items = {"ENV_115_ORGANIZE_STRM_EMBY_HOST": "http://emby:8096",
                 "ENV_115_ORGANIZE_STRM_EMBY_API_KEY": "k", "ENV_115_COOKIES": ""}
    updates, synced = main.ttd_sync_updates(env_items, {}, [], {})
    assert updates == {"EMBY_HOST": "http://emby:8096", "EMBY_API_KEY": "k"}
    assert synced == ["Emby"]


def test_ttd_public_never_leaks_password():
    public = main.ttd_public({"connected": True, "base_url": "http://ttd:12366",
                              "username": "xymhh", "password": "secret"})
    assert "password" not in public
    assert public["connected"] is True
