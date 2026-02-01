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
                InlineKeyboardButton("💰 Wallet", callback_data="wallet"),
                InlineKeyboardButton("📊 Top Wallets", callback_data="top")
            ],
            [
                InlineKeyboardButton("📋 My List", callback_data="list"),
                InlineKeyboardButton("📈 Positions", callback_data="positions")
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
            "/start - Main menu\n"
            "/wallet - Show wallet address & balance\n"
            "/top - Top wallets by score\n"
            "/track <address> - Start tracking wallet\n"
            "/untrack <address> - Stop tracking\n"
            "/list - My tracked wallets\n"
            "/analyze <address> - Deep AI analysis\n"
            "/status - Bot status & toggle\n"
            "/stats - My trading statistics\n"
            "/positions - Open positions\n"
            "/help - This message"
        )
        
        await update.message.reply_text(text, parse_mode="HTML")
    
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
