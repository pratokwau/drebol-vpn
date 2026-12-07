from telegram import Update
from telegram.ext import ContextTypes
from config import ADMIN_ID, load_config, save_config
from core.subscription import is_subscribed, subscribe_keyboard, subscribe_text
from handlers.user import (
    handle_about, handle_back_start, handle_my_sub, handle_my_paid_sub, handle_my_lte,
    handle_app_add,
    handle_how_to, handle_renew_sub, handle_referral,
    handle_copy_sub, handle_enter_promo, handle_remove_promo,
    handle_qr_code, handle_reissue_key, handle_reissue_do, handle_prices, handle_info,
    handle_pay_invoice, handle_tariff_pick, handle_my_devices, handle_dev_del,
    handle_dev_buy_menu, handle_dev_buy,
    handle_gift_pick, handle_gift_tariff, handle_gift_pay,
)
from handlers.admin import (
    handle_admin_panel, handle_set_channel, handle_git_update,
    handle_set_privacy_url, handle_set_terms_url, handle_documents_menu,
    handle_set_refund_url, handle_set_rules_url, handle_set_consent_url,
    handle_channel_menu, handle_dashboard, handle_healthcheck,
    handle_find_user, handle_user_profile,
    handle_set_log_channel, handle_clear_log_channel,
    handle_support_group_settings, handle_set_support_group, handle_clear_support_group,
    handle_set_support_token,
    handle_remind_settings, handle_toggle_remind, handle_set_remind,
    handle_toggle_remind_trials, handle_remind_test, handle_set_remind_quiet,
    handle_dm_user, handle_payment_stats,
)
from features.winback import (
    handle_winback_settings, handle_toggle_winback, handle_toggle_winback_paid,
    handle_set_winback, handle_winback_test,
)
from features.fraud import (
    handle_fraud_menu, handle_fraud_toggle, handle_fraud_scan, handle_fraud_ok,
    handle_fraud_list, handle_fraud_pair, handle_fraud_stop, handle_fraud_ip_toggle,
    handle_fraud_recheck,
)
from services.remnawave import (
    handle_rw_menu, handle_rw_url, handle_rw_token, handle_rw_test,
    handle_rw_links, handle_rw_links_edit, handle_rw_link_set,
    handle_rw_tags, handle_rw_tags_apply,
    handle_rw_links_reset,
    handle_rw_yandex, handle_rw_yandex_sub, handle_rw_yandex_whitelist,
    handle_rw_squads, handle_rw_squad_toggle,
    handle_rw_usage, handle_rw_usage_node, handle_rw_usage_all,
    handle_rw_usage_period, handle_rw_usage_set, handle_rw_usage_custom,
    handle_panel_sync, handle_panel_sync_menu, handle_panel_names_sync,
)
from features.backup import (
    handle_backup_menu, handle_backup_export, handle_backup_import,
    handle_backup_apply,
)
from handlers.yandex_cloud import (
    handle_yc_menu, handle_yc_resources, handle_yc_dns, handle_yc_billing,
)
from web.site_deploy import (
    handle_site_menu, handle_site_server, handle_site_domain,
    handle_site_deploy, handle_site_cert, handle_site_delete,
    handle_site_check, handle_site_auto,
)
from handlers.support import open_support
from core.maintenance import (
    handle_maintenance_menu, handle_maintenance_toggle,
    handle_maintenance_text, handle_feature_toggle,
)
from handlers.control import (
    handle_control_menu, handle_activity_feed, handle_user_activity,
    handle_online,
    handle_connect_help_menu, handle_connect_help_toggle, handle_connect_help_set,
    handle_log_filter_menu, handle_log_filter_kind, handle_log_filter_date,
    handle_log_filter_user_prompt, handle_log_filter_user_pick,
    handle_log_filter_user_clear, handle_log_filter_clear,
    handle_export_menu, handle_export, handle_storage_menu,
    handle_retention_set, handle_purge_now,
    _log_filter, _save_log_filter,
)
from features.staff import (
    is_helper, helper_can, handle_helper_panel, handle_helper_card, handle_helper_perm,
    handle_helpers_menu, handle_helper_add, handle_helper_del,
    handle_helper_support, handle_helper_invite,
)
from handlers.confirm import confirm_gate
from features.blacklist import (
    handle_bl_menu, handle_bl_list, handle_bl_view, handle_bl_add_start, handle_bl_new,
    handle_bl_check_start, handle_bl_add_apply, handle_bl_del, handle_bl_stop, handle_bl_readd,
    handle_bl_sync_now, handle_bl_remote_toggle, handle_bl_reason, handle_bl_term,
)
from features.promos import (
    handle_promo_give_start, handle_promo_give_for, handle_promo_give_custom,
    handle_promo_give_pick, handle_promo_give_do, handle_promo_seg, handle_promo_seg_pick,
    handle_promo_seg_preview, handle_promo_seg_do, handle_promo_income,
    handle_promo_menu, handle_promo_list, handle_promo_view, handle_promo_uses,
    handle_promo_toggle, handle_promo_delete, handle_promo_first, handle_promo_edit,
    handle_promo_clean, handle_promo_clean_do, handle_promo_create, handle_promo_draft,
    handle_promo_new_ask, handle_promo_new_set, handle_promo_new_save,
    handle_promo_batch, handle_promo_batch_n, handle_promo_batch_go, handle_promo_find,
)
from handlers.payments import (
    handle_payments_menu, handle_payment_view,
    handle_payments_period, handle_pay_period_ask,
)
from handlers.tariffs import (
    handle_tariffs_menu, handle_tariff_view, handle_tariff_toggle,
    handle_tariff_delete, handle_tariff_delete_confirm, handle_tariff_add,
    handle_tariff_edit,
)
from handlers.payprovider import (
    handle_pay_provider_menu, handle_platega_menu,
    handle_platega_set_merchant, handle_platega_set_secret,
    handle_platega_test, handle_platega_balance,
    handle_platega_settings, handle_platega_payment,
    handle_platega_refund, handle_platega_refund_do,
)
from handlers.netcheck import (
    handle_netcheck_menu, handle_netcheck_run,
    handle_netcheck_settings, handle_netcheck_toggle,
)
from handlers.downtime import handle_downtime_menu
from handlers.reconcile import (
    handle_reconcile_menu, handle_reconcile_run, handle_reconcile_fix,
)
from handlers.morning import (
    handle_morning_menu, handle_morning_toggle, handle_morning_set_time,
    handle_morning_run_now,
)
from handlers.finance import (
    handle_servers_menu, handle_server_view, handle_server_add,
    handle_server_edit_price, handle_server_edit_day,
    handle_server_del, handle_server_del_ok,
    handle_server_mark, handle_server_paid_answer,
)
from handlers.channel_post import (
    handle_chpost_menu, handle_chpost_new, handle_chpost_sign_view,
    handle_chpost_sign_edit, handle_chpost_sign_del,
    handle_chpost_photo_add, handle_chpost_photo_del, handle_chpost_photo_next,
    handle_chpost_pick, handle_chpost_toggle, handle_chpost_pick_done,
    handle_chpost_buttons_skip, handle_chpost_edit_text,
    handle_chpost_toggle_sign, handle_chpost_send, handle_chpost_cancel,
)
from handlers.broadcast import (
    handle_broadcast_start, handle_broadcast_segment,
    handle_bcast_buttons_add, handle_bcast_buttons_skip,
    handle_bcast_edit_text, handle_bcast_cancel, handle_bcast_send,
    handle_bcast_photo_add, handle_bcast_photo_skip, handle_bcast_photo_del,
)
from adminsub.handlers import (
    handle_admin_subs_menu, handle_presets_menu,
    handle_preset_expire, handle_preset_hwid, handle_preset_traffic,
    handle_preset_lte,
    handle_create_sub, handle_sub_view, handle_sub_delete, handle_sub_toggle,
    handle_sub_settings, handle_sub_edit_expire,
    handle_sub_edit_hwid, handle_sub_edit_traffic, handle_sub_edit_lte,
    handle_sub_extend, handle_sub_reduce, handle_sub_devices, handle_sub_ips,
    handle_sub_hwid_del, handle_sub_hwid_clear, handle_sub_reissue,
    handle_subs_names_sync,
    handle_admin_search, handle_sub_freeze, handle_sub_history,
)
from paidsub.handlers import (
    handle_paid_subs_menu, handle_paid_presets_menu,
    handle_paid_preset_hwid, handle_paid_preset_traffic,
    handle_paid_preset_lte, handle_paid_lte_fallback,
    handle_paid_lte_limit_toggle,
    handle_paid_lte_fallback_set, handle_paid_lte_check_now,
    handle_paid_squads_menu, handle_paid_issued_squads,
    handle_paid_issued_squad_toggle, handle_paid_lte_squads,
    handle_paid_lte_squad_toggle,
    handle_paid_preset_trial,
    handle_paid_create_sub, handle_paid_create_type,
    handle_paid_sub_view, handle_paid_sub_delete, handle_paid_sub_toggle,
    handle_paid_sub_unfreeze, handle_paid_sub_topic,
    handle_approve, handle_reject, handle_request_sub,
    handle_paid_sub_freeze, handle_paid_sub_extend, handle_paid_sub_reduce,
    handle_paid_bulk_menu, handle_paid_bulk_extend, handle_paid_bulk_reduce,
    handle_paid_bulk_hwid, handle_paid_bulk_lte, handle_paid_bulk_limits_apply,
    handle_paid_device_price, handle_paid_device_max,
    handle_paid_devices, handle_paid_ips, handle_paid_hwid_del,
    handle_paid_hwid_clear, handle_paid_sub_reissue, handle_paid_sub_history,
    handle_paid_sub_settings, handle_paid_sub_edit_expire,
    handle_paid_sub_edit_hwid, handle_paid_sub_edit_traffic,
    handle_paid_sub_edit_lte, handle_paid_sub_edit_trial,
    handle_referral_settings, handle_set_referral_bonus, handle_set_referral_invited_bonus,
    handle_toggle_auto_trial, handle_paid_bulk_apply,
    handle_paid_search, handle_paid_requests,
)


def _is_admin(update: Update) -> bool:
    return update.effective_user.id == ADMIN_ID


async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    adm = _is_admin(update)
    # Помощнику открыты только разделы поддержки — белым списком
    helper = not adm and is_helper(update.effective_user.id)
    staff_cb = helper and helper_can(data, update.effective_user.id)

    if data == "noop":
        return

    # Опасные кнопки админки: сначала «Точно?», выполняем только после «Да»
    if adm:
        data = await confirm_gate(query, data)
        if data is None:
            return

    # Техработы и выключенные функции. На админа и на работу помощника не действуют.
    if not adm and not staff_cb:
        import core.maintenance as mnt
        if mnt.is_maintenance():
            context.user_data.pop("state", None)
            await mnt.show_maintenance(query=query)
            return
        feat = mnt.feature_for_callback(data)
        if data == "my_paid_sub":
            from paidsub.storage import get_paid_sub_by_tg_id
            has_sub = await get_paid_sub_by_tg_id(update.effective_user.id)
            # без подписки эта кнопка ведёт к выдаче триала
            feat = "subscription" if has_sub else "trial"
        if feat and not mnt.feature_enabled(feat):
            await mnt.show_feature_off(feat, query=query)
            return

    # Чёрный список: остаётся только поддержка — чтобы можно было оспорить
    if not adm and not staff_cb:
        from features.blacklist import entry as bl_entry, user_may, show_blocked
        if not user_may(data):
            ble = await bl_entry(update.effective_user.id)
            if ble:
                context.user_data.pop("state", None)
                await show_blocked(ble, query=query)
                return

    # Проверка подписки для не-админов
    if data != "check_sub" and not adm and not staff_cb:
        if not await is_subscribed(context.bot, update.effective_user.id):
            user = update.effective_user
            await query.edit_message_text(
                subscribe_text(user.first_name),
                parse_mode="HTML",
                reply_markup=subscribe_keyboard(),
            )
            return

    if data == "check_sub":
        user = update.effective_user
        if not await is_subscribed(context.bot, user.id):
            await query.edit_message_text(
                subscribe_text(user.first_name, retry=True),
                parse_mode="HTML",
                reply_markup=subscribe_keyboard(),
            )
            return
        # подписался на канал — сразу выдаём пробный период и показываем его
        from handlers.user import ensure_trial, start_screen
        try:
            fresh = await ensure_trial(
                user, context,
                on_start=lambda: query.edit_message_text("⏳ Готовлю ваш доступ…"))
        except Exception:
            fresh = False
        text, markup = await start_screen(user, fresh=fresh)
        try:
            await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup,
                                          disable_web_page_preview=True)
        except Exception:
            # Правка сообщения не прошла — меню обязано дойти, шлём новым
            try:
                await query.message.reply_text(
                    text, parse_mode="HTML", reply_markup=markup,
                    disable_web_page_preview=True)
            except Exception:
                pass
        return

    # ── Юзер ─────────────────────────────────────────────────────────────────
    if data == "back_start":
        context.user_data.pop("state", None)
        await handle_back_start(query, update.effective_user)
    elif data == "my_paid_sub":
        from paidsub.storage import get_paid_sub_by_tg_id
        if await get_paid_sub_by_tg_id(update.effective_user.id):
            await handle_my_paid_sub(query)
        else:
            await handle_request_sub(query, context)
    elif data == "renew_sub":
        await handle_renew_sub(query)
    elif data == "enter_promo":
        await handle_enter_promo(query, context)
    elif data == "remove_promo":
        await handle_remove_promo(query, context)
    elif data == "pay_invoice":
        await handle_pay_invoice(query, context)
    elif data.startswith("pay_invoice:"):
        _p = data.split(":")
        await handle_pay_invoice(query, context, int(_p[1]),
                                 int(_p[2]) if len(_p) > 2 else None)
    elif data.startswith("tariff_pick:"):
        _p = data.split(":")
        await handle_tariff_pick(query, context, int(_p[1]),
                                 int(_p[2]) if len(_p) > 2 else None)
    elif data == "gift_pick":
        await handle_gift_pick(query)
    elif data.startswith("gift_tariff:"):
        await handle_gift_tariff(query, context, int(data.split(":")[1]))
    elif data == "gift_pay":
        await handle_gift_pay(query, context)
    elif data == "my_sub":
        await handle_my_sub(query)
    elif data == "my_lte":
        await handle_my_lte(query, "paid")
    elif data == "my_lte_admin":
        await handle_my_lte(query, "admin")
    elif data == "news_no_channel":
        await query.answer("Канал пока не настроен. Попробуйте позже", show_alert=True)
    elif data == "how_to":
        await handle_how_to(query)
    elif data == "about":
        await handle_about(query)
    elif data == "prices":
        await handle_prices(query)
    elif data == "referral":
        await handle_referral(query, context)
    elif data == "copy_sub":
        await handle_copy_sub(query, context)
    elif data == "info":
        await handle_info(query)
    elif data.startswith("app_add:"):
        await handle_app_add(query, data.split(":")[1])
    elif data == "qr_code":
        await handle_qr_code(query, context)
    elif data == "reissue_key":
        await handle_reissue_key(query, context)
    elif data == "reissue_do":
        await handle_reissue_do(query, context)
    elif data == "my_devices":
        await handle_my_devices(query, context)
    elif data.startswith("dev_del:"):
        await handle_dev_del(query, context, data.split(":", 1)[1])
    elif data == "dev_buy_menu":
        await handle_dev_buy_menu(query, context)
    elif data.startswith("dev_buy:"):
        await handle_dev_buy(query, context, int(data.split(":")[1]))
    elif data == "support_open":
        # экран со ссылкой на отдельного бота поддержки
        await open_support(query, update.effective_user.id)

    # ── Только админ ─────────────────────────────────────────────────────────
    elif not adm and not staff_cb:
        await query.edit_message_text("⛔ Нет доступа.")

    elif data == "admin_panel":
        context.user_data.pop("state", None)
        if helper:
            await handle_helper_panel(query)
        else:
            await handle_admin_panel(query)
    elif data == "reconcile_menu":
        await handle_reconcile_menu(query, context)
    elif data == "reconcile_run":
        await handle_reconcile_run(query, context)
    elif data == "reconcile_fix":
        await handle_reconcile_fix(query, context)
    elif data == "morning_menu":
        await handle_morning_menu(query, context)
    elif data.startswith("morning_toggle:"):
        await handle_morning_toggle(
            query, context, data.split(":", 1)[1])
    elif data == "morning_set_time":
        await handle_morning_set_time(query, context)
    elif data == "morning_run_now":
        await handle_morning_run_now(query, context)
    elif data == "channel_menu":
        await handle_channel_menu(query)

    elif data == "toggle_force_sub":
        cfg = load_config()
        cfg["force_subscribe"] = not cfg.get("force_subscribe", False)
        save_config(cfg)
        await handle_channel_menu(query)
    elif data == "set_channel":
        await handle_set_channel(query, context)
    elif data == "documents_menu":
        await handle_documents_menu(query)
    elif data == "set_privacy_url":
        await handle_set_privacy_url(query, context)
    elif data == "set_terms_url":
        await handle_set_terms_url(query, context)
    elif data == "set_refund_url":
        await handle_set_refund_url(query, context)
    elif data == "set_rules_url":
        await handle_set_rules_url(query, context)
    elif data == "set_consent_url":
        await handle_set_consent_url(query, context)
    elif data == "git_update":
        await handle_git_update(query)
    elif data == "dashboard":
        await handle_dashboard(query)
    elif data == "mnt_menu":
        await handle_maintenance_menu(query, context)
    elif data == "mnt_toggle":
        await handle_maintenance_toggle(query, context)
    elif data == "mnt_text":
        await handle_maintenance_text(query, context)
    elif data.startswith("mnt_feature:"):
        await handle_feature_toggle(query, context, data.split(":", 1)[1])
    elif data == "ctl_menu":
        await handle_control_menu(query, context)
    elif data.startswith("act_feed:"):
        _, scope, pg = data.split(":")
        await handle_activity_feed(query, scope, int(pg), context)
    elif data.startswith("act_filter:"):
        scope = data.split(":", 1)[1]
        f = _log_filter(context)
        f["scope"] = scope
        _save_log_filter(context, f)
        await handle_log_filter_menu(query, context)
    elif data.startswith("act_fk:"):
        await handle_log_filter_kind(query, context, data.split(":", 1)[1])
    elif data.startswith("act_fd:"):
        await handle_log_filter_date(query, context, data.split(":", 1)[1])
    elif data == "act_fu":
        await handle_log_filter_user_prompt(query, context)
    elif data.startswith("act_fu_pick:"):
        await handle_log_filter_user_pick(query, context, int(data.split(":", 1)[1]))
    elif data == "act_fu_clear":
        await handle_log_filter_user_clear(query, context)
    elif data.startswith("act_fapply:"):
        await handle_activity_feed(query, data.split(":", 1)[1], 1, context)
    elif data == "act_fclear":
        await handle_log_filter_clear(query, context)
    elif data == "log_export_menu":
        await handle_export_menu(query, context)
    elif data.startswith("log_export:"):
        kind = data.split(":", 1)[1]
        if kind == "user":
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            from core.states import AWAITING_LOG_EXPORT_USER
            context.user_data["state"] = AWAITING_LOG_EXPORT_USER
            await query.edit_message_text(
                "👤 <b>Выгрузка по человеку</b>\n\nПришли TG ID, @username или имя.",
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup(
                    [[InlineKeyboardButton("◀️ К выгрузке", callback_data="log_export_menu")]]),
            )
        else:
            await handle_export(query, context, kind)
    elif data.startswith("log_export_pick:"):
        await handle_export(query, context, "user", int(data.split(":", 1)[1]))
    elif data == "log_storage_menu":
        await handle_storage_menu(query, context)
    elif data.startswith("log_retention:"):
        await handle_retention_set(query, context, int(data.split(":", 1)[1]))
    elif data == "log_purge_now":
        await handle_purge_now(query, context)
    elif data.startswith("user_feed:"):
        _, uid, scope, pg = data.split(":")
        await handle_user_activity(query, int(uid), int(pg), scope)
    elif data.startswith("user_activity:"):
        _, uid, pg = data.split(":")
        await handle_user_activity(query, int(uid), int(pg))
    elif data == "ctl_online":
        await handle_online(query)
    elif data == "ctl_ch_menu":
        await handle_connect_help_menu(query, context)
    elif data == "ctl_ch_toggle":
        await handle_connect_help_toggle(query, context)
    elif data.startswith("ctl_ch_set:"):
        await handle_connect_help_set(query, context, int(data.split(":")[1]))
    elif data == "helper_support":
        await handle_helper_support(query, context)
    elif data == "helpers_menu":
        await handle_helpers_menu(query, context)
    elif data.startswith("helper_card:"):
        await handle_helper_card(query, int(data.split(":")[1]), context)
    elif data.startswith("helper_invite:"):
        await handle_helper_invite(query, context, int(data.split(":")[1]))
    elif data.startswith("helper_perm:"):
        _, huid, perm = data.split(":", 2)
        await handle_helper_perm(query, context, int(huid), perm)
    elif data == "helper_add":
        await handle_helper_add(query, context)
    elif data.startswith("helper_del:"):
        await handle_helper_del(query, context, int(data.split(":")[1]))

    # Чёрный список
    elif data == "bl_menu":
        await handle_bl_menu(query, context)
    elif data.startswith("bl_list:"):
        _, scope, pg = data.split(":")
        await handle_bl_list(query, scope, int(pg))
    elif data.startswith("bl_view:"):
        await handle_bl_view(query, int(data.split(":")[1]))
    elif data == "bl_add":
        await handle_bl_add_start(query, context)
    elif data == "bl_check":
        await handle_bl_check_start(query, context)
    elif data.startswith("bl_add_for:"):
        await handle_bl_new(query, context, int(data.split(":")[1]))
    elif data.startswith("bl_reason:"):
        await handle_bl_reason(query, context, data.split(":")[1])
    elif data.startswith("bl_term:"):
        await handle_bl_term(query, context, data.split(":")[1])
    elif data == "bl_add_apply":
        await handle_bl_add_apply(query, context)
    elif data.startswith("bl_del:"):
        await handle_bl_del(query, context, int(data.split(":")[1]))
    elif data.startswith("bl_stop:"):
        await handle_bl_stop(query, context, int(data.split(":")[1]))
    elif data.startswith("bl_readd:"):
        await handle_bl_readd(query, context, int(data.split(":")[1]))
    elif data == "bl_sync":
        await handle_bl_sync_now(query, context)
    elif data == "bl_remote_toggle":
        await handle_bl_remote_toggle(query, context)
    elif data.startswith("payments:"):
        _, st, pg = data.split(":")
        await handle_payments_menu(query, context, st, int(pg))
    elif data.startswith("payment_view:"):
        await handle_payment_view(query, int(data.split(":")[1]))
    elif data == "payperiod_ask":
        await handle_pay_period_ask(query, context)
    elif data.startswith("payperiod:"):
        parts = data.split(":")
        if parts[1] == "custom":
            await handle_payments_period(query, context, "custom",
                                         int(parts[2]), parts[3], parts[4])
        else:
            await handle_payments_period(query, context, parts[1],
                                         int(parts[2]))
    elif data == "healthcheck":
        await handle_healthcheck(query)
    elif data == "find_user":
        await handle_find_user(query, context)
    elif data.startswith("user_profile:"):
        await handle_user_profile(query, int(data.split(":")[1]))
    elif data.startswith("dm_user:"):
        await handle_dm_user(query, int(data.split(":")[1]), context)
    elif data.startswith("payment_stats:"):
        await handle_payment_stats(query, int(data.split(":")[1]))
    elif data == "cab_menu":
        from web.webapi import handle_cabinet_menu
        await handle_cabinet_menu(query, context)
    elif data == "cab_find":
        from web.webapi import handle_cabinet_find
        await handle_cabinet_find(query, context)
    elif data == "cab_check":
        from web.webapi import handle_cabinet_check
        await handle_cabinet_check(query, context)
    elif data == "cab_toggle":
        from web.webapi import handle_cabinet_toggle
        await handle_cabinet_toggle(query, context)
    elif data in ("cab_public", "cab_port", "cab_upstream"):
        from web.webapi import handle_cabinet_ask
        await handle_cabinet_ask(query, context, data.split("_")[1])
    elif data == "cab_turnstile":
        from web.webapi import handle_turnstile_menu
        await handle_turnstile_menu(query, context)
    elif data in ("cab_turnstile_site", "cab_turnstile_secret"):
        from web.webapi import handle_turnstile_ask
        await handle_turnstile_ask(query, context, data.split("_")[2])
    elif data == "set_log_channel":
        await handle_set_log_channel(query, context)
    elif data == "clear_log_channel":
        await handle_clear_log_channel(query)
    elif data == "support_group_settings":
        await handle_support_group_settings(query)
    elif data == "set_support_group":
        await handle_set_support_group(query, context)
    elif data == "set_support_token":
        await handle_set_support_token(query, context)
    elif data == "clear_support_group":
        await handle_clear_support_group(query)
    elif data == "rw_menu":
        await handle_rw_menu(query, context)
    elif data == "rw_links":
        await handle_rw_links(query, context)
    elif data == "rw_links_edit":
        await handle_rw_links_edit(query, context)
    elif data == "rw_links_reset":
        await handle_rw_links_reset(query, context)
    elif data == "rw_tags":
        await handle_rw_tags(query, context)
    elif data == "rw_tags_apply":
        await handle_rw_tags_apply(query, context)
    elif data.startswith("rw_link_set:"):
        await handle_rw_link_set(query, context, data.split(":", 1)[1])
    elif data == "rw_yandex":
        await handle_yc_menu(query, context)
    elif data == "rw_yandex_sub":
        await handle_rw_yandex_sub(query, context)
    elif data == "rw_yandex_whitelist":
        await handle_rw_yandex_whitelist(query, context)
    elif data == "rw_cdn_guide":
        # Старая кнопка «Инструкция: CDN» — ведёт на настройку зеркала.
        await handle_rw_yandex_sub(query, context)
    elif data == "yc_menu":
        await handle_yc_menu(query, context)
    elif data == "yc_resources":
        await handle_yc_resources(query, context)
    elif data == "yc_dns":
        await handle_yc_dns(query, context)
    elif data == "yc_billing":
        await handle_yc_billing(query, context)
    elif data == "rw_downtime":
        await handle_downtime_menu(query, context)
    elif data == "rw_url":
        await handle_rw_url(query, context)
    elif data == "rw_token":
        await handle_rw_token(query, context)
    elif data == "rw_test":
        await handle_rw_test(query, context)
    elif data == "rw_squads":
        await handle_rw_squads(query, context)
    elif data.startswith("rw_squad:"):
        await handle_rw_squad_toggle(query, context, data.split(":", 1)[1])
    elif data == "rw_usage":
        await handle_rw_usage(query, context)
    elif data == "rw_usage_period":
        await handle_rw_usage_period(query, context)
    elif data.startswith("rw_usage_set:"):
        await handle_rw_usage_set(query, context, data.split(":", 1)[1])
    elif data == "rw_usage_custom":
        await handle_rw_usage_custom(query, context)
    elif data.startswith("rw_usage_node:"):
        _parts = data.split(":")
        await handle_rw_usage_node(query, context, _parts[1],
                                   int(_parts[2]) if len(_parts) > 2 else 1)
    elif data.startswith("rw_usage_all:"):
        await handle_rw_usage_all(query, context,
                                  int(data.split(":", 1)[1] or 1))
    elif data == "panel_sync_menu":
        await handle_panel_sync_menu(query, context)
    elif data == "panel_names_sync":
        await handle_panel_names_sync(query, context)
    elif data == "panel_sync":
        await handle_panel_sync(query, context)
    elif data == "backup_menu":
        await handle_backup_menu(query, context)
    elif data == "backup_export":
        await handle_backup_export(query, context)
    elif data == "backup_import":
        await handle_backup_import(query, context)
    elif data == "backup_apply":
        await handle_backup_apply(query, context)
    elif data == "web_menu":
        from web.webapi import handle_web_menu
        await handle_web_menu(query, context)
    elif data == "site_menu":
        context.user_data.pop("state", None)
        await handle_site_menu(query)
    elif data == "site_texts":
        context.user_data.pop("state", None)
        from web.site_deploy import handle_site_texts_menu
        await handle_site_texts_menu(query, context)
    elif data.startswith("site_txt_sec:"):
        sec = data.split(":", 1)[1]
        from web.site_deploy import handle_site_texts_menu
        await handle_site_texts_menu(query, context, section=sec)
    elif data.startswith("site_txt_edit:"):
        field = data.split(":", 1)[1]
        from web.site_deploy import handle_site_text_edit_ask
        await handle_site_text_edit_ask(query, context, field)
    elif data == "site_txt_reset":
        from web.site_deploy import handle_site_text_reset_ask
        await handle_site_text_reset_ask(query, context)
    elif data == "site_txt_do_reset":
        from web.site_deploy import handle_site_text_reset_do
        await handle_site_text_reset_do(query, context)
    elif data == "site_server":
        await handle_site_server(query, context)
    elif data == "site_domain":
        await handle_site_domain(query, context)
    elif data == "site_deploy":
        await handle_site_deploy(query, context)
    elif data == "site_cert":
        await handle_site_cert(query, context)
    elif data == "site_check":
        await handle_site_check(query, context)
    elif data == "site_auto":
        await handle_site_auto(query, context)
    elif data == "site_delete":
        await handle_site_delete(query, context)
    elif data == "fraud_menu":
        await handle_fraud_menu(query)
    elif data == "fraud_toggle":
        await handle_fraud_toggle(query)
    elif data == "fraud_scan":
        await handle_fraud_scan(query, context)
    elif data == "fraud_ip_toggle":
        await handle_fraud_ip_toggle(query)
    elif data.startswith("fraud_list:"):
        await handle_fraud_list(query, data.split(":", 1)[1])
    elif data.startswith("fraud_pair:"):
        _p = data.split(":")
        await handle_fraud_pair(query, int(_p[1]), int(_p[2]))
    elif data.startswith("fraud_recheck:"):
        _p = data.split(":")
        await handle_fraud_recheck(query, context, int(_p[1]), int(_p[2]))
    elif data.startswith("fraud_stop:"):
        _p = data.split(":")
        await handle_fraud_stop(query, context, int(_p[1]), int(_p[2]), int(_p[3]))
    elif data.startswith("fraud_ok:"):
        _f = data.split(":")
        await handle_fraud_ok(query, int(_f[1]), int(_f[2]))
    elif data == "toggle_remind_trials":
        await handle_toggle_remind_trials(query)
    elif data == "remind_test":
        await handle_remind_test(query, context)
    elif data == "set_remind_quiet":
        await handle_set_remind_quiet(query, context)
    elif data == "remind_settings":
        await handle_remind_settings(query)
    elif data == "toggle_remind":
        await handle_toggle_remind(query)
    elif data == "set_remind_first":
        await handle_set_remind(query, context, "first")
    elif data == "set_remind_second":
        await handle_set_remind(query, context, "second")
    elif data == "set_remind_third":
        await handle_set_remind(query, context, "third")
    elif data == "winback_settings":
        await handle_winback_settings(query)
    elif data == "toggle_winback":
        await handle_toggle_winback(query)
    elif data == "toggle_winback_paid":
        await handle_toggle_winback_paid(query)
    elif data == "winback_test":
        await handle_winback_test(query, context)
    elif data in ("set_winback_days", "set_winback_percent", "set_winback_days2",
                  "set_winback_percent2", "set_winback_life"):
        await handle_set_winback(query, context, data.removeprefix("set_winback_"))
    elif data == "toggle_auto_trial":
        await handle_toggle_auto_trial(query)
    elif data == "broadcast":
        await handle_broadcast_start(query, context)
    elif data.startswith("bcast_seg:"):
        await handle_broadcast_segment(query, context, data.split(":")[1])
    elif data == "bcast_buttons_add":
        await handle_bcast_buttons_add(query, context)
    elif data == "bcast_buttons_skip":
        await handle_bcast_buttons_skip(query, context)
    elif data == "bcast_photo_add":
        await handle_bcast_photo_add(query, context)
    elif data == "bcast_photo_skip":
        await handle_bcast_photo_skip(query, context)
    elif data == "bcast_photo_del":
        await handle_bcast_photo_del(query, context)
    elif data == "bcast_edit_text":
        await handle_bcast_edit_text(query, context)
    elif data == "bcast_send":
        await handle_bcast_send(query, context)
    elif data == "bcast_cancel":
        await handle_bcast_cancel(query, context)
    elif data == "chpost_menu":
        await handle_chpost_menu(query, context)
    elif data == "chpost_new":
        await handle_chpost_new(query, context)
    elif data == "chpost_sign_view":
        await handle_chpost_sign_view(query, context)
    elif data == "chpost_sign_edit":
        await handle_chpost_sign_edit(query, context)
    elif data == "chpost_sign_del":
        await handle_chpost_sign_del(query, context)
    elif data == "chpost_photo_add":
        await handle_chpost_photo_add(query, context)
    elif data == "chpost_photo_del":
        await handle_chpost_photo_del(query, context)
    elif data == "chpost_photo_next":
        await handle_chpost_photo_next(query, context)
    elif data == "chpost_pick":
        await handle_chpost_pick(query, context)
    elif data.startswith("chpost_tgl:"):
        await handle_chpost_toggle(query, context, data.split(":", 1)[1])
    elif data == "chpost_pick_done":
        await handle_chpost_pick_done(query, context)
    elif data == "chpost_buttons_skip":
        await handle_chpost_buttons_skip(query, context)
    elif data == "chpost_edit_text":
        await handle_chpost_edit_text(query, context)
    elif data == "chpost_toggle_sign":
        await handle_chpost_toggle_sign(query, context)
    elif data == "chpost_send":
        await handle_chpost_send(query, context)
    elif data == "chpost_cancel":
        await handle_chpost_cancel(query, context)

    # Админские подписки
    elif data == "admin_subs":
        await handle_admin_subs_menu(query)
    elif data.startswith("subs_page:"):
        _sp = data.split(":")
        if len(_sp) >= 4:
            await handle_admin_subs_menu(query, int(_sp[3]), _sp[1], _sp[2])
        else:
            await handle_admin_subs_menu(query, int(_sp[1]))
    elif data == "admin_sub_search":
        await handle_admin_search(query, context)
    elif data == "create_sub":
        await handle_create_sub(query, context)
    elif data == "subs_names_sync":
        await handle_subs_names_sync(query, context)
    elif data == "sub_presets":
        await handle_presets_menu(query)
    elif data == "preset_expire":
        await handle_preset_expire(query, context)
    elif data == "preset_hwid":
        await handle_preset_hwid(query, context)
    elif data == "preset_traffic":
        await handle_preset_traffic(query, context)
    elif data == "preset_lte":
        await handle_preset_lte(query, context)
    elif data.startswith("sub_view:"):
        await handle_sub_view(query, int(data.split(":")[1]))
    elif data.startswith("sub_toggle:"):
        await handle_sub_toggle(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_freeze:"):
        await handle_sub_freeze(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_history:"):
        _sh = data.split(":")
        await handle_sub_history(query, int(_sh[1]),
                                 int(_sh[2]) if len(_sh) > 2 else 1)
    elif data.startswith("sub_delete:"):
        await handle_sub_delete(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_extend:"):
        await handle_sub_extend(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_reduce:"):
        await handle_sub_reduce(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_devices:"):
        await handle_sub_devices(query, int(data.split(":")[1]))
    elif data.startswith("sub_ips:"):
        await handle_sub_ips(query, int(data.split(":")[1]))
    elif data.startswith("sub_hwid_del:"):
        _, sid, ref = data.split(":", 2)
        await handle_sub_hwid_del(query, context, int(sid), ref)
    elif data.startswith("sub_hwid_clear:"):
        await handle_sub_hwid_clear(query, context, int(data.split(":")[1]))
    elif data.startswith("sub_reissue:"):
        await handle_sub_reissue(query, context, int(data.split(":")[1]))
    elif data.startswith("sub_settings:"):
        await handle_sub_settings(query, int(data.split(":")[1]))
    elif data.startswith("sub_edit_expire:"):
        await handle_sub_edit_expire(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_edit_hwid:"):
        await handle_sub_edit_hwid(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_edit_traffic:"):
        await handle_sub_edit_traffic(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_edit_lte:"):
        await handle_sub_edit_lte(query, int(data.split(":")[1]), context)

    # Платные подписки
    elif data == "paid_subs":
        await handle_paid_subs_menu(query)
    elif data.startswith("paid_subs:"):
        _, scope, sort, pg = data.split(":")
        await handle_paid_subs_menu(query, int(pg), scope, sort)
    elif data == "paid_create_sub":
        await handle_paid_create_sub(query, context)
    elif data.startswith("paid_create_type:"):
        await handle_paid_create_type(query, context, data.split(":", 1)[1])
    elif data == "tariffs_menu":
        await handle_tariffs_menu(query, context)
    elif data == "tariff_add":
        await handle_tariff_add(query, context)
    elif data.startswith("tariff_view:"):
        await handle_tariff_view(query, int(data.split(":")[1]))
    elif data.startswith("tariff_toggle:"):
        await handle_tariff_toggle(query, context, int(data.split(":")[1]))
    elif data.startswith("tariff_del_ok:"):
        await handle_tariff_delete_confirm(query, context, int(data.split(":")[1]))
    elif data.startswith("tariff_del:"):
        await handle_tariff_delete(query, int(data.split(":")[1]))
    elif data.startswith("tariff_price:"):
        await handle_tariff_edit(query, context, int(data.split(":")[1]), "price")
    elif data.startswith("tariff_period:"):
        await handle_tariff_edit(query, context, int(data.split(":")[1]), "period")
    elif data == "pay_provider_menu":
        await handle_pay_provider_menu(query, context)
    elif data == "platega_menu":
        await handle_platega_menu(query, context)
    elif data == "servers_menu":
        await handle_servers_menu(query, context)
    elif data == "server_add":
        await handle_server_add(query, context)
    elif data.startswith("server_view:"):
        await handle_server_view(query, int(data.split(":", 1)[1]))
    elif data.startswith("server_edit_price:"):
        await handle_server_edit_price(query, context, int(data.split(":", 1)[1]))
    elif data.startswith("server_edit_day:"):
        await handle_server_edit_day(query, context, int(data.split(":", 1)[1]))
    elif data.startswith("server_del_ok:"):
        await handle_server_del_ok(query, int(data.split(":", 1)[1]))
    elif data.startswith("server_del:"):
        await handle_server_del(query, int(data.split(":", 1)[1]))
    elif data.startswith("server_mark:"):
        _sid, _status = data.split(":")[1], data.split(":")[2]
        await handle_server_mark(query, int(_sid), _status)
    elif data.startswith("server_paid:"):
        _sid, _ans = data.split(":")[1], data.split(":")[2]
        await handle_server_paid_answer(query, int(_sid), _ans)
    elif data == "platega_set_merchant":
        await handle_platega_set_merchant(query, context)
    elif data == "platega_set_secret":
        await handle_platega_set_secret(query, context)
    elif data == "platega_test":
        await handle_platega_test(query, context)
    elif data == "platega_balance":
        await handle_platega_balance(query, context)
    elif data.startswith("platega_payment:"):
        await handle_platega_payment(query, context, data.split(":", 1)[1])
    elif data.startswith("platega_refund:"):
        await handle_platega_refund(query, context, int(data.split(":", 1)[1]))
    elif data.startswith("platega_refund_ok:"):
        _pid, _rev = data.split(":")[1], data.split(":")[2]
        await handle_platega_refund_do(query, context, int(_pid), _rev == "1")
    elif data == "platega_settings":
        await handle_platega_settings(query, context)
    elif data == "netcheck_menu":
        await handle_netcheck_menu(query, context)
    elif data == "netcheck_run":
        await handle_netcheck_run(query, context)
    elif data == "netcheck_settings":
        await handle_netcheck_settings(query, context)
    elif data.startswith("netcheck_toggle:"):
        _kind, _idx = data.split(":")[1], data.split(":")[2]
        await handle_netcheck_toggle(query, context, _kind, int(_idx))
    elif data == "paid_sub_presets":
        await handle_paid_presets_menu(query)
    elif data == "paid_preset_trial":
        await handle_paid_preset_trial(query, context)
    elif data == "paid_preset_hwid":
        await handle_paid_preset_hwid(query, context)
    elif data == "paid_preset_traffic":
        await handle_paid_preset_traffic(query, context)
    elif data == "paid_preset_lte":
        await handle_paid_preset_lte(query, context)
    elif data == "paid_squads_menu":
        await handle_paid_squads_menu(query, context)
    elif data == "paid_issued_squads":
        await handle_paid_issued_squads(query, context)
    elif data.startswith("paid_issued_squad:"):
        await handle_paid_issued_squad_toggle(query, context, data.split(":")[1])
    elif data == "paid_lte_squads":
        await handle_paid_lte_squads(query, context)
    elif data.startswith("paid_lte_squad:"):
        await handle_paid_lte_squad_toggle(query, context, data.split(":", 1)[1])
    elif data == "paid_lte_fallback":
        await handle_paid_lte_fallback(query, context)
    elif data == "paid_lte_limit_toggle":
        await handle_paid_lte_limit_toggle(query, context)
    elif data == "paid_lte_fallback_off":
        await handle_paid_lte_fallback_set(query, context, None)
    elif data.startswith("paid_lte_fallback:"):
        await handle_paid_lte_fallback_set(query, context, data.split(":", 1)[1])
    elif data == "paid_lte_check_now":
        await handle_paid_lte_check_now(query, context)
    elif data.startswith("paid_sub_view:"):
        await handle_paid_sub_view(query, int(data.split(":")[1]))
    elif data.startswith("paid_devices:"):
        await handle_paid_devices(query, int(data.split(":")[1]))
    elif data.startswith("paid_ips:"):
        await handle_paid_ips(query, int(data.split(":")[1]))
    elif data.startswith("paid_sub_history:"):
        _hp = data.split(":")
        await handle_paid_sub_history(
            query, int(_hp[1]), int(_hp[2]) if len(_hp) > 2 else 1)
    elif data.startswith("paid_sub_reissue:"):
        await handle_paid_sub_reissue(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_hwid_del:"):
        _, sid, ref = data.split(":", 2)
        await handle_paid_hwid_del(query, context, int(sid), ref)
    elif data.startswith("paid_hwid_clear:"):
        await handle_paid_hwid_clear(query, context, int(data.split(":")[1]))
    elif data.startswith("paid_sub_toggle:"):
        await handle_paid_sub_toggle(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_delete:"):
        await handle_paid_sub_delete(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_freeze:"):
        await handle_paid_sub_freeze(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_unfreeze:"):
        await handle_paid_sub_unfreeze(query, int(data.split(":")[1]), context)
    elif data.startswith("sub_topic:"):
        await handle_paid_sub_topic(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_extend:"):
        await handle_paid_sub_extend(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_reduce:"):
        await handle_paid_sub_reduce(query, int(data.split(":")[1]), context)
    elif data == "paid_bulk_menu" or data.startswith("paid_bulk_menu:"):
        await handle_paid_bulk_menu(
            query, context, data.split(":", 1)[1] if ":" in data else "all")
    elif data == "paid_bulk_extend" or data.startswith("paid_bulk_extend:"):
        await handle_paid_bulk_extend(
            query, context, data.split(":", 1)[1] if ":" in data else "all")
    elif data == "paid_bulk_reduce" or data.startswith("paid_bulk_reduce:"):
        await handle_paid_bulk_reduce(
            query, context, data.split(":", 1)[1] if ":" in data else "all")
    elif data == "paid_device_price":
        await handle_paid_device_price(query, context)
    elif data == "paid_device_max":
        await handle_paid_device_max(query, context)
    elif data == "paid_bulk_hwid" or data.startswith("paid_bulk_hwid:"):
        await handle_paid_bulk_hwid(
            query, context, data.split(":", 1)[1] if ":" in data else "all")
    elif data == "paid_bulk_lte" or data.startswith("paid_bulk_lte:"):
        await handle_paid_bulk_lte(
            query, context, data.split(":", 1)[1] if ":" in data else "all")
    elif data == "paid_sub_search":
        await handle_paid_search(query, context)
    elif data == "paid_requests":
        await handle_paid_requests(query)
    elif data == "paid_bulk_limits_apply":
        await handle_paid_bulk_limits_apply(query, context)
    elif data == "paid_bulk_apply":
        await handle_paid_bulk_apply(query, context)
    elif data.startswith("paid_sub_settings:"):
        await handle_paid_sub_settings(query, int(data.split(":")[1]))
    elif data.startswith("paid_sub_edit_expire:"):
        await handle_paid_sub_edit_expire(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_edit_hwid:"):
        await handle_paid_sub_edit_hwid(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_edit_traffic:"):
        await handle_paid_sub_edit_traffic(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_edit_lte:"):
        await handle_paid_sub_edit_lte(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_sub_edit_trial:"):
        await handle_paid_sub_edit_trial(query, int(data.split(":")[1]), context)
    elif data == "referral_settings":
        await handle_referral_settings(query)
    elif data == "set_referral_bonus":
        await handle_set_referral_bonus(query, context)
    elif data == "set_referral_invited_bonus":
        await handle_set_referral_invited_bonus(query, context)
    elif data == "promo_menu":
        await handle_promo_menu(query, context)
    elif data.startswith("promo_list:"):
        _, tab, pg = data.split(":")
        await handle_promo_list(query, tab, int(pg))
    elif data == "promo_create":
        await handle_promo_create(query, context)
    elif data == "promo_find":
        await handle_promo_find(query, context)
    elif data == "promo_clean":
        await handle_promo_clean(query, context)
    elif data == "promo_clean_do":
        await handle_promo_clean_do(query, context)
    elif data == "promo_batch":
        await handle_promo_batch(query, context)
    elif data.startswith("promo_batch_n:"):
        await handle_promo_batch_n(query, context, int(data.split(":")[1]))
    elif data.startswith("promo_batch_go:"):
        _, kind, val, cnt = data.split(":")
        await handle_promo_batch_go(query, context, kind, int(val), int(cnt))
    elif data.startswith("promo_new_ask:"):
        await handle_promo_new_ask(query, context, data.split(":")[1])
    elif data == "promo_new_back":
        await handle_promo_draft(query, context)
    elif data.startswith("promo_new_reward:"):
        _, kind, val = data.split(":")
        await handle_promo_new_set(query, context, "reward", f"{kind}:{val}")
    elif data.startswith("promo_new_limit:"):
        await handle_promo_new_set(query, context, "limit", data.split(":")[1])
    elif data.startswith("promo_new_days:"):
        await handle_promo_new_set(query, context, "days", data.split(":")[1])
    elif data == "promo_new_first":
        await handle_promo_new_set(query, context, "first", "")
    elif data == "promo_new_save":
        await handle_promo_new_save(query, context)
    elif data == "promo_give":
        await handle_promo_give_start(query, context)
    elif data.startswith("promo_give_for:"):
        await handle_promo_give_for(query, context, int(data.split(":")[1]))
    elif data.startswith("promo_give_custom:"):
        await handle_promo_give_custom(query, context, int(data.split(":")[1]))
    elif data.startswith("promo_give_pick:"):
        _, uid, kind, val = data.split(":")
        await handle_promo_give_pick(query, context, int(uid), kind, int(val))
    elif data.startswith("promo_give_do:"):
        _, uid, kind, val = data.split(":")
        await handle_promo_give_do(query, context, int(uid), kind, int(val))
    elif data == "promo_seg":
        await handle_promo_seg(query, context)
    elif data.startswith("promo_seg_pick:"):
        await handle_promo_seg_pick(query, context, data.split(":")[1])
    elif data.startswith("promo_seg_val:"):
        _, kind, val, seg = data.split(":")
        await handle_promo_seg_preview(query, context, kind, int(val), seg)
    elif data == "promo_seg_do":
        await handle_promo_seg_do(query, context)
    elif data == "promo_income":
        await handle_promo_income(query)
    elif data.startswith("promo_view:"):
        await handle_promo_view(query, int(data.split(":")[1]))
    elif data.startswith("promo_uses:"):
        await handle_promo_uses(query, int(data.split(":")[1]))
    elif data.startswith("promo_first:"):
        await handle_promo_first(query, int(data.split(":")[1]))
    elif data.startswith("promo_edit:"):
        _, pid, what = data.split(":")
        await handle_promo_edit(query, context, int(pid), what)
    elif data.startswith("promo_toggle:"):
        await handle_promo_toggle(query, int(data.split(":")[1]))
    elif data.startswith("promo_delete:"):
        await handle_promo_delete(query, int(data.split(":")[1]))
    elif data.startswith("paid_approve:"):
        await handle_approve(query, int(data.split(":")[1]), context)
    elif data.startswith("paid_reject:"):
        await handle_reject(query, int(data.split(":")[1]), context)
