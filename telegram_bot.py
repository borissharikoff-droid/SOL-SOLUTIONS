"""
SOL SOLUTIONS - Telegram Bot
Интерфейс управления через Telegram
"""
import logging
from typing import Optional

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, 
    ContextTypes, MessageHandler, filters
)

from config import TELEGRAM_BOT_TOKEN, TELEGRAM_USER_ID
from database import db
from wallet import wallet_manager
from collector import collector
from trader import copy_trader
from ai.scorer import wallet_scorer
from discovery import discovery
from autopilot import autopilot

logger = logging.getLogger(__name__)


class TelegramBot:
    """Telegram бот для управления"""
    
    def __init__(self):
        self._app: Optional[Application] = None
        self._trading_enabled = False
    
    async def init(self):
        """Инициализация бота"""
        self._app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
        
        # Команды
        self._app.add_handler(CommandHandler("start", self._cmd_start))
        self._app.add_handler(CommandHandler("wallet", self._cmd_wallet))
        self._app.add_handler(CommandHandler("top", self._cmd_top))
        self._app.add_handler(CommandHandler("track", self._cmd_track))
        self._app.add_handler(CommandHandler("untrack", self._cmd_untrack))
        self._app.add_handler(CommandHandler("list", self._cmd_list))
        self._app.add_handler(CommandHandler("analyze", self._cmd_analyze))
        self._app.add_handler(CommandHandler("status", self._cmd_status))
        self._app.add_handler(CommandHandler("stats", self._cmd_stats))
        self._app.add_handler(CommandHandler("positions", self._cmd_positions))
        self._app.add_handler(CommandHandler("help", self._cmd_help))
        self._app.add_handler(CommandHandler("discover", self._cmd_discover))
        self._app.add_handler(CommandHandler("recommend", self._cmd_recommend))
        self._app.add_handler(CommandHandler("autotrack", self._cmd_autotrack))
        self._app.add_handler(CommandHandler("autopilot", self._cmd_autopilot))
        self._app.add_handler(CommandHandler("stop", self._cmd_stop))
        self._app.add_handler(CommandHandler("export", self._cmd_export))
        
        # Callback query handler
        self._app.add_handler(CallbackQueryHandler(self._handle_callback))
        
        # Установим callback для алертов
        copy_trader.on_alert(self._send_alert)
        
        logger.info("[BOT] Telegram bot initialized")
    
    async def start(self):
        """Запустить бота"""
        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling(drop_pending_updates=True)
        logger.info("[BOT] Telegram bot started")
        
        # Отправляем приветствие
        await self._send_message("🚀 SOL SOLUTIONS Bot запущен!")
    
    async def stop(self):
        """Остановить бота"""
        if self._app:
            await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()
    
    def _is_authorized(self, user_id: int) -> bool:
        """Проверка авторизации"""
        return user_id == TELEGRAM_USER_ID
    
    async def _send_message(self, text: str):
        """Отправить сообщение владельцу"""
        try:
            await self._app.bot.send_message(
                chat_id=TELEGRAM_USER_ID,
                text=text,
                parse_mode="HTML"
            )
        except Exception as e:
            logger.error(f"[BOT] Send message error: {e}")
    
    async def _send_alert(self, message: str):
        """Callback для алертов от трейдера"""
        await self._send_message(message)
    
    # ==================== COMMANDS ====================
    
    async def _cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Главное меню"""
        if not self._is_authorized(update.effective_user.id):
            await update.message.reply_text("⛔ Access denied")
            return
        
        keyboard = [
            [
                InlineKeyboardButton("🚀 START AUTOPILOT", callback_data="autopilot_start")
            ],
            [
                InlineKeyboardButton("⏹️ STOP", callback_data="autopilot_stop"),
                InlineKeyboardButton("📊 Status", callback_data="autopilot_status")
            ],
            [
                InlineKeyboardButton("💰 Wallet", callback_data="wallet"),
                InlineKeyboardButton("📈 Positions", callback_data="positions")
            ],
            [
                InlineKeyboardButton("📉 Stats", callback_data="stats"),
                InlineKeyboardButton("📋 Tracked", callback_data="list")
            ],
            [
                InlineKeyboardButton("🤖 Status", callback_data="status"),
                InlineKeyboardButton("📉 Stats", callback_data="stats")
            ]
        ]
        
        balance = await wallet_manager.get_balance()
        positions = await db.get_my_open_positions()
        tracked = await db.get_tracked_wallets()
        
        text = (
            "🚀 <b>SOL SOLUTIONS</b>\n\n"
            f"💰 Balance: <b>{balance:.4f} SOL</b>\n"
            f"📈 Open positions: <b>{len(positions)}</b>\n"
            f"👀 Tracking: <b>{len(tracked)}</b> wallets\n"
            f"🤖 Trading: <b>{'ON ✅' if self._trading_enabled else 'OFF ❌'}</b>\n\n"
            "Use buttons below or commands:\n"
            "/help - show all commands"
        )
        
        await update.message.reply_text(
            text,
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="HTML"
        )
    
    async def _cmd_wallet(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать кошелёк"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        balance = await wallet_manager.get_balance()
        address = wallet_manager.address
        
        text = (
            "💰 <b>My Wallet</b>\n\n"
            f"Address:\n<code>{address}</code>\n\n"
            f"Balance: <b>{balance:.4f} SOL</b>\n\n"
            "💡 Send SOL to this address to fund your trading"
        )
        
        await update.message.reply_text(text, parse_mode="HTML")
    
    async def _cmd_top(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Топ кошельков"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        top_wallets = await db.get_top_wallets(limit=10)
        
        if not top_wallets:
            await update.message.reply_text("📊 No wallets in database yet")
            return
        
        lines = ["📊 <b>Top Wallets by Smart Score</b>\n"]
        
        for i, w in enumerate(top_wallets, 1):
            tier = wallet_scorer.get_tier(w.smart_score)
            tracking = "👀" if w.is_tracking else ""
            lines.append(
                f"{i}. [{tier}] <code>{w.address[:8]}...</code>\n"
                f"   Score: {w.smart_score:.0f} | WR: {w.winrate:.0f}% | PnL: {w.total_pnl:.1f} SOL {tracking}"
            )
        
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    
    async def _cmd_track(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Добавить кошелёк для отслеживания"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        if not context.args:
            await update.message.reply_text(
                "Usage: /track <wallet_address>\n"
                "Example: /track 7xKXtg2CW87d97TXJSDpbD5jBkheTqA83TZRuJosgAsU"
            )
            return
        
        address = context.args[0]
        
        # Валидация адреса
        if len(address) != 44 and len(address) != 43:
            await update.message.reply_text("❌ Invalid Solana address")
            return
        
        await update.message.reply_text(f"🔍 Analyzing wallet {address[:8]}...")
        
        # Анализируем кошелёк
        stats = await collector.process_wallet_history(address)
        
        # Рассчитываем скор
        score = wallet_scorer.calculate_score_simple(stats)
        tier = wallet_scorer.get_tier(score)
        
        # Обновляем скор в БД
        wallet = await db.get_wallet(address)
        if wallet:
            wallet.smart_score = score
            wallet.is_tracking = True
            await db.update_wallet(wallet)
        
        await update.message.reply_text(
            f"✅ <b>Wallet added to tracking!</b>\n\n"
            f"Address: <code>{address[:16]}...</code>\n"
            f"Tier: <b>[{tier}]</b>\n"
            f"Smart Score: <b>{score:.0f}</b>/100\n"
            f"Winrate: <b>{stats.get('winrate', 0):.1f}%</b>\n"
            f"Total PnL: <b>{stats.get('total_pnl', 0):.2f} SOL</b>\n"
            f"Trades: <b>{stats.get('total_trades', 0)}</b>",
            parse_mode="HTML"
        )
    
    async def _cmd_untrack(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Убрать кошелёк из отслеживания"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        if not context.args:
            await update.message.reply_text("Usage: /untrack <wallet_address>")
            return
        
        address = context.args[0]
        await db.set_tracking(address, False)
        
        await update.message.reply_text(f"✅ Wallet {address[:8]}... removed from tracking")
    
    async def _cmd_list(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Список отслеживаемых кошельков"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        wallets = await db.get_tracked_wallets()
        
        if not wallets:
            await update.message.reply_text(
                "📋 No tracked wallets\n\n"
                "Use /track <address> to add one"
            )
            return
        
        lines = ["📋 <b>Tracked Wallets</b>\n"]
        
        for w in wallets:
            tier = wallet_scorer.get_tier(w.smart_score)
            banned = "🚫" if w.is_banned else ""
            lines.append(
                f"[{tier}] <code>{w.address[:12]}...</code> {banned}\n"
                f"   Score: {w.smart_score:.0f} | WR: {w.winrate:.0f}%"
            )
        
        lines.append(f"\n<i>Total: {len(wallets)} wallets</i>")
        
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    
    async def _cmd_analyze(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Глубокий анализ кошелька"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        if not context.args:
            await update.message.reply_text("Usage: /analyze <wallet_address>")
            return
        
        address = context.args[0]
        await update.message.reply_text(f"🔍 Deep analyzing {address[:8]}...")
        
        # Анализируем
        stats = await collector.process_wallet_history(address)
        
        # AI анализ
        from ai.analyzer import ai_analyzer
        wallet_analysis = await ai_analyzer.analyze_wallet_pattern({
            "address": address,
            "total_pnl": stats.get("total_pnl", 0),
            "winrate": stats.get("winrate", 0),
            "trades_count": stats.get("total_trades", 0)
        })
        
        # Скор
        score = wallet_scorer.calculate_score_simple(stats)
        breakdown = wallet_scorer.calculate_score(stats)
        
        text = (
            f"🔬 <b>Deep Analysis</b>\n\n"
            f"Address: <code>{address[:16]}...</code>\n\n"
            f"<b>📊 Statistics:</b>\n"
            f"Total PnL: {stats.get('total_pnl', 0):.2f} SOL\n"
            f"Winrate: {stats.get('winrate', 0):.1f}%\n"
            f"Trades: {stats.get('total_trades', 0)}\n\n"
            f"<b>🎯 Smart Score: {score:.0f}/100 [{breakdown.tier}]</b>\n"
            f"├ PnL: {breakdown.pnl_score:.0f}\n"
            f"├ Winrate: {breakdown.winrate_score:.0f}\n"
            f"├ Risk/Reward: {breakdown.risk_reward_score:.0f}\n"
            f"├ Timing: {breakdown.timing_score:.0f}\n"
            f"└ Activity: {breakdown.activity_score:.0f}\n\n"
        )
        
        if wallet_analysis:
            text += (
                f"<b>🤖 AI Analysis:</b>\n"
                f"Type: {wallet_analysis.get('trader_type', 'unknown')}\n"
                f"Risk: {wallet_analysis.get('risk_profile', 'unknown')}\n"
                f"Copy recommendation: {wallet_analysis.get('copy_recommendation', 0)}/100\n"
            )
            
            if wallet_analysis.get("is_scammer"):
                text += f"\n⚠️ <b>SCAM WARNING:</b> {wallet_analysis.get('scam_indicators', [])}"
        
        await update.message.reply_text(text, parse_mode="HTML")
    
    async def _cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Статус бота"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        keyboard = [
            [
                InlineKeyboardButton(
                    "🟢 Turn ON" if not self._trading_enabled else "🔴 Turn OFF",
                    callback_data="toggle_trading"
                )
            ]
        ]
        
        status = "ACTIVE ✅" if self._trading_enabled else "INACTIVE ❌"
        
        await update.message.reply_text(
            f"🤖 <b>Bot Status</b>\n\n"
            f"Trading: <b>{status}</b>",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="HTML"
        )
    
    async def _cmd_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Статистика сделок"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        stats = await db.get_my_stats()
        
        total = stats.get("total_trades", 0) or 0
        wins = stats.get("winning_trades", 0) or 0
        pnl = stats.get("total_pnl", 0) or 0
        avg = stats.get("avg_pnl_percent", 0) or 0
        
        winrate = (wins / total * 100) if total > 0 else 0
        
        await update.message.reply_text(
            f"📉 <b>My Trading Stats</b>\n\n"
            f"Total trades: <b>{total}</b>\n"
            f"Winning: <b>{wins}</b> ({winrate:.0f}%)\n"
            f"Total PnL: <b>{pnl:+.4f} SOL</b>\n"
            f"Avg PnL: <b>{avg:+.1f}%</b>",
            parse_mode="HTML"
        )
    
    async def _cmd_positions(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Открытые позиции"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        positions = await db.get_my_open_positions()
        
        if not positions:
            await update.message.reply_text("📈 No open positions")
            return
        
        lines = ["📈 <b>Open Positions</b>\n"]
        
        for pos in positions:
            lines.append(
                f"• {pos.get('token_symbol', pos['token_mint'][:8])}\n"
                f"  Entry: {pos['buy_amount_sol']:.4f} SOL\n"
                f"  Tokens: {pos['tokens_received']:,.0f}"
            )
        
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    
    async def _cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Помощь"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        text = (
            "📚 <b>Commands</b>\n\n"
            "<b>🚀 AUTOPILOT:</b>\n"
            "/autopilot - Start full autopilot mode\n"
            "/stop - Stop everything\n\n"
            "<b>Manual controls:</b>\n"
            "/discover - Find wallets manually\n"
            "/recommend - See recommendations\n"
            "/autotrack - Track top wallets\n\n"
            "<b>Info:</b>\n"
            "/wallet - Your wallet & balance\n"
            "/positions - Open positions\n"
            "/stats - Trading statistics\n"
            "/list - Tracked wallets\n"
            "/analyze <address> - AI analysis\n"
        )
        
        await update.message.reply_text(text, parse_mode="HTML")
    
    async def _cmd_discover(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Запустить автоматический поиск кошельков"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        await update.message.reply_text(
            "🔍 <b>Starting wallet discovery...</b>\n\n"
            "This will:\n"
            "• Fetch top traders from GMGN\n"
            "• Find early buyers of successful tokens\n"
            "• Analyze trending token traders\n\n"
            "⏳ This may take 2-5 minutes...",
            parse_mode="HTML"
        )
        
        # Прогресс callback
        async def on_progress(msg: str):
            try:
                await self._send_message(msg)
            except:
                pass
        
        # Инициализируем discovery если нужно
        await discovery.init()
        
        # Запускаем поиск
        results = await discovery.run_full_discovery(on_progress=on_progress)
        
        # Показываем топ 10
        if results:
            lines = ["🏆 <b>Top Discovered Wallets</b>\n"]
            for i, w in enumerate(results[:10], 1):
                tier = wallet_scorer.get_tier(w["smart_score"])
                lines.append(
                    f"{i}. [{tier}] <code>{w['address'][:12]}...</code>\n"
                    f"   Score: {w['smart_score']:.0f} | WR: {w['winrate']:.0f}% | PnL: {w['total_pnl']:.1f} SOL"
                )
            
            lines.append(f"\n<i>Total found: {len(results)} wallets</i>")
            lines.append("\nUse /recommend to see recommendations")
            lines.append("Use /autotrack to auto-track top wallets")
            
            await update.message.reply_text("\n".join(lines), parse_mode="HTML")
        else:
            await update.message.reply_text("❌ No wallets found. Try again later.")
    
    async def _cmd_recommend(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показать рекомендации"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        await discovery.init()
        recommendations = await discovery.get_recommendations(limit=10)
        
        if not recommendations:
            await update.message.reply_text(
                "📋 No recommendations yet.\n\n"
                "Run /discover first to find wallets."
            )
            return
        
        lines = ["💡 <b>Recommended Wallets to Track</b>\n"]
        
        for i, w in enumerate(recommendations, 1):
            lines.append(
                f"{i}. [{w['tier']}] <code>{w['address'][:16]}...</code>\n"
                f"   Score: {w['smart_score']:.0f} | WR: {w['winrate']:.0f}% | "
                f"PnL: {w['total_pnl']:.1f} SOL | Trades: {w['trades_count']}"
            )
        
        lines.append("\n<i>Use /track <address> to start tracking</i>")
        lines.append("<i>Or /autotrack to track all recommendations</i>")
        
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    
    async def _cmd_autotrack(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Автоматически добавить топ кошельки"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        # Получаем лимит из аргументов
        limit = 5
        if context.args:
            try:
                limit = min(int(context.args[0]), 20)
            except:
                pass
        
        await discovery.init()
        recommendations = await discovery.get_recommendations(limit=limit)
        
        if not recommendations:
            await update.message.reply_text(
                "❌ No wallets to track.\n"
                "Run /discover first."
            )
            return
        
        added = 0
        lines = ["✅ <b>Auto-tracking enabled for:</b>\n"]
        
        for w in recommendations:
            await db.set_tracking(w["address"], True)
            added += 1
            lines.append(
                f"• [{w['tier']}] {w['address'][:12]}... (Score: {w['smart_score']:.0f})"
            )
        
        lines.append(f"\n<b>Added {added} wallets to tracking!</b>")
        lines.append("\nUse /status to enable copy trading")
        
        await update.message.reply_text("\n".join(lines), parse_mode="HTML")
    
    async def _cmd_autopilot(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Запустить автопилот"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        # Проверяем баланс
        balance = await wallet_manager.get_balance()
        
        if balance < 0.1:
            await update.message.reply_text(
                f"⚠️ <b>Need more SOL to start!</b>\n\n"
                f"Current balance: {balance:.4f} SOL\n"
                f"Minimum required: 0.1 SOL\n\n"
                f"Send SOL to:\n<code>{wallet_manager.address}</code>",
                parse_mode="HTML"
            )
            return
        
        await update.message.reply_text(
            "🚀 <b>Starting Autopilot...</b>\n\n"
            "The bot will now:\n"
            "• Find top wallets automatically\n"
            "• Track the best traders\n"
            "• Copy their trades\n"
            "• Exit when they exit\n"
            "• Learn and adapt\n\n"
            "⏳ Initializing...",
            parse_mode="HTML"
        )
        
        # Устанавливаем callback для статусов
        autopilot.on_status(self._send_alert)
        
        # Запускаем автопилот
        import asyncio
        asyncio.create_task(autopilot.start())
        self._trading_enabled = True
    
    async def _cmd_stop(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Остановить всё"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        await autopilot.stop()
        self._trading_enabled = False
        
        await update.message.reply_text(
            "⏹️ <b>Autopilot STOPPED</b>\n\n"
            "All trading halted.",
            parse_mode="HTML"
        )
    
    async def _cmd_export(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Экспорт приватного ключа"""
        if not self._is_authorized(update.effective_user.id):
            return
        
        import base58
        
        # Получаем приватный ключ
        private_key_bytes = bytes(wallet_manager.keypair)
        private_key_base58 = base58.b58encode(private_key_bytes).decode()
        
        await update.message.reply_text(
            f"🔐 <b>WALLET EXPORT</b>\n\n"
            f"⚠️ SAVE THIS! Add to Railway env variables:\n\n"
            f"<b>Address:</b>\n<code>{wallet_manager.address}</code>\n\n"
            f"<b>Private Key (base58):</b>\n<code>{private_key_base58}</code>\n\n"
            f"⚠️ <b>NEVER SHARE THIS WITH ANYONE!</b>\n\n"
            f"In Railway: Settings → Variables → Add:\n"
            f"<code>WALLET_PRIVATE_KEY={private_key_base58}</code>",
            parse_mode="HTML"
        )
    
    # ==================== CALLBACKS ====================
    
    async def _handle_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обработка callback от inline кнопок"""
        query = update.callback_query
        await query.answer()
        
        if not self._is_authorized(query.from_user.id):
            return
        
        data = query.data
        
        if data == "toggle_trading":
            self._trading_enabled = not self._trading_enabled
            
            if self._trading_enabled:
                # Запускаем трейдинг
                import asyncio
                asyncio.create_task(copy_trader.start())
                await query.edit_message_text(
                    "🤖 <b>Bot Status</b>\n\nTrading: <b>ACTIVE ✅</b>\n\nCopy trading started!",
                    parse_mode="HTML"
                )
            else:
                await copy_trader.stop()
                await query.edit_message_text(
                    "🤖 <b>Bot Status</b>\n\nTrading: <b>INACTIVE ❌</b>",
                    parse_mode="HTML"
                )
        
        elif data == "wallet":
            balance = await wallet_manager.get_balance()
            address = wallet_manager.address
            await query.edit_message_text(
                f"💰 <b>My Wallet</b>\n\n"
                f"Address:\n<code>{address}</code>\n\n"
                f"Balance: <b>{balance:.4f} SOL</b>",
                parse_mode="HTML"
            )
        
        elif data == "top":
            top_wallets = await db.get_top_wallets(limit=10)
            lines = ["📊 <b>Top Wallets</b>\n"]
            for i, w in enumerate(top_wallets, 1):
                tier = wallet_scorer.get_tier(w.smart_score)
                lines.append(f"{i}. [{tier}] {w.address[:8]}... | {w.smart_score:.0f}")
            await query.edit_message_text("\n".join(lines) if top_wallets else "No wallets yet", parse_mode="HTML")
        
        elif data == "list":
            wallets = await db.get_tracked_wallets()
            lines = ["📋 <b>Tracked</b>\n"]
            for w in wallets:
                lines.append(f"• {w.address[:12]}... | Score: {w.smart_score:.0f}")
            await query.edit_message_text("\n".join(lines) if wallets else "No tracked wallets", parse_mode="HTML")
        
        elif data == "positions":
            positions = await db.get_my_open_positions()
            lines = ["📈 <b>Positions</b>\n"]
            for pos in positions:
                lines.append(f"• {pos['token_mint'][:8]}... | {pos['buy_amount_sol']:.4f} SOL")
            await query.edit_message_text("\n".join(lines) if positions else "No open positions", parse_mode="HTML")
        
        elif data == "status":
            status = "ACTIVE ✅" if self._trading_enabled else "INACTIVE ❌"
            keyboard = [[InlineKeyboardButton(
                "🔴 Turn OFF" if self._trading_enabled else "🟢 Turn ON",
                callback_data="toggle_trading"
            )]]
            await query.edit_message_text(
                f"🤖 Trading: <b>{status}</b>",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode="HTML"
            )
        
        elif data == "discover":
            await query.edit_message_text(
                "🔍 <b>Starting wallet discovery...</b>\n\n"
                "⏳ This may take 2-5 minutes.\n"
                "Progress will be sent as messages.",
                parse_mode="HTML"
            )
            
            import asyncio
            
            async def on_progress(msg):
                await self._send_message(msg)
            
            results = await discovery.run_full_discovery(on_progress=on_progress)
            
            if results:
                lines = ["🏆 <b>Discovery Complete!</b>\n"]
                for i, w in enumerate(results[:5], 1):
                    tier = wallet_scorer.get_tier(w["smart_score"])
                    lines.append(f"{i}. [{tier}] {w['address'][:10]}... Score:{w['smart_score']:.0f}")
                lines.append(f"\nFound {len(results)} wallets total")
                lines.append("\nUse /recommend or /autotrack")
                await self._send_message("\n".join(lines))
        
        elif data == "recommend":
            recommendations = await discovery.get_recommendations(limit=5)
            if recommendations:
                lines = ["💡 <b>Recommendations</b>\n"]
                for i, w in enumerate(recommendations, 1):
                    lines.append(f"{i}. [{w['tier']}] {w['address'][:10]}... | {w['smart_score']:.0f}")
                lines.append("\n/autotrack to add all")
                await query.edit_message_text("\n".join(lines), parse_mode="HTML")
            else:
                await query.edit_message_text("No recommendations. Run /discover first.", parse_mode="HTML")
        
        elif data == "autopilot_start":
            balance = await wallet_manager.get_balance()
            
            if balance < 0.1:
                await query.edit_message_text(
                    f"⚠️ <b>Need more SOL!</b>\n\n"
                    f"Balance: {balance:.4f} SOL\n"
                    f"Need: 0.1+ SOL\n\n"
                    f"Deposit to:\n<code>{wallet_manager.address}</code>",
                    parse_mode="HTML"
                )
                return
            
            await query.edit_message_text(
                "🚀 <b>Starting Autopilot...</b>\n\n"
                "Initializing...",
                parse_mode="HTML"
            )
            
            autopilot.on_status(self._send_alert)
            
            import asyncio
            asyncio.create_task(autopilot.start())
            self._trading_enabled = True
        
        elif data == "autopilot_stop":
            await autopilot.stop()
            self._trading_enabled = False
            await query.edit_message_text(
                "⏹️ <b>Autopilot STOPPED</b>",
                parse_mode="HTML"
            )
        
        elif data == "autopilot_status":
            status = await autopilot.get_status()
            
            running_text = "🟢 RUNNING" if status["running"] else "🔴 STOPPED"
            
            await query.edit_message_text(
                f"📊 <b>Autopilot Status</b>\n\n"
                f"Status: <b>{running_text}</b>\n"
                f"Balance: <b>{status['balance_sol']:.4f} SOL</b>\n"
                f"Tracking: <b>{status['tracked_wallets']}</b> wallets\n"
                f"Positions: <b>{status['open_positions']}</b> open\n"
                f"Total trades: <b>{status['total_trades']}</b>\n"
                f"Total PnL: <b>{status['total_pnl']:+.4f} SOL</b>",
                parse_mode="HTML"
            )
        
        elif data == "stats":
            stats = await db.get_my_stats()
            total = stats.get("total_trades", 0) or 0
            pnl = stats.get("total_pnl", 0) or 0
            await query.edit_message_text(
                f"📉 <b>Stats</b>\n\nTrades: {total}\nPnL: {pnl:+.4f} SOL",
                parse_mode="HTML"
            )


# Глобальный экземпляр
telegram_bot = TelegramBot()
