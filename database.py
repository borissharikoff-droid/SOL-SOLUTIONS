"""
SOL SOLUTIONS - Database Manager
SQLite с поддержкой async через aiosqlite
"""
import aiosqlite
import asyncio
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from dataclasses import dataclass

from config import DB_PATH

logger = logging.getLogger(__name__)


@dataclass
class Wallet:
    """Кошелёк для отслеживания"""
    address: str
    total_pnl: float = 0.0
    winrate: float = 0.0
    trades_count: int = 0
    winning_trades: int = 0
    smart_score: float = 0.0
    is_tracking: bool = False
    is_banned: bool = False
    ban_reason: str = ""
    first_seen: str = ""
    last_trade: str = ""
    metadata: str = "{}"


@dataclass
class Trade:
    """Сделка"""
    id: int = 0
    wallet_address: str = ""
    token_mint: str = ""
    token_symbol: str = ""
    
    # Entry
    entry_time: str = ""
    entry_price: float = 0.0
    entry_mcap: float = 0.0
    entry_liquidity: float = 0.0
    buy_amount_sol: float = 0.0
    tokens_received: float = 0.0
    
    # Exit
    exit_time: str = ""
    exit_price: float = 0.0
    sell_amount_tokens: float = 0.0
    sell_amount_sol: float = 0.0
    
    # Results
    pnl_sol: float = 0.0
    pnl_percent: float = 0.0
    is_open: bool = True
    
    # AI Analysis
    ai_entry_reason: str = ""
    ai_exit_reason: str = ""
    ai_score: float = 0.0


@dataclass
class BotConfig:
    """Настройки бота"""
    key: str
    value: str


class Database:
    """Async SQLite Database Manager"""
    
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._connection: Optional[aiosqlite.Connection] = None
    
    async def connect(self):
        """Подключиться к базе данных"""
        self._connection = await aiosqlite.connect(self.db_path)
        self._connection.row_factory = aiosqlite.Row
        await self._create_tables()
        logger.info(f"[DB] Connected to {self.db_path}")
    
    async def close(self):
        """Закрыть подключение"""
        if self._connection:
            await self._connection.close()
            logger.info("[DB] Connection closed")
    
    async def _create_tables(self):
        """Создать таблицы"""
        await self._connection.executescript("""
            -- Кошельки
            CREATE TABLE IF NOT EXISTS wallets (
                address TEXT PRIMARY KEY,
                total_pnl REAL DEFAULT 0,
                winrate REAL DEFAULT 0,
                trades_count INTEGER DEFAULT 0,
                winning_trades INTEGER DEFAULT 0,
                smart_score REAL DEFAULT 0,
                is_tracking INTEGER DEFAULT 0,
                is_banned INTEGER DEFAULT 0,
                ban_reason TEXT DEFAULT '',
                first_seen TEXT DEFAULT '',
                last_trade TEXT DEFAULT '',
                metadata TEXT DEFAULT '{}'
            );
            
            -- Сделки
            CREATE TABLE IF NOT EXISTS trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wallet_address TEXT NOT NULL,
                token_mint TEXT NOT NULL,
                token_symbol TEXT DEFAULT '',
                
                entry_time TEXT NOT NULL,
                entry_price REAL DEFAULT 0,
                entry_mcap REAL DEFAULT 0,
                entry_liquidity REAL DEFAULT 0,
                buy_amount_sol REAL DEFAULT 0,
                tokens_received REAL DEFAULT 0,
                
                exit_time TEXT DEFAULT '',
                exit_price REAL DEFAULT 0,
                sell_amount_tokens REAL DEFAULT 0,
                sell_amount_sol REAL DEFAULT 0,
                
                pnl_sol REAL DEFAULT 0,
                pnl_percent REAL DEFAULT 0,
                is_open INTEGER DEFAULT 1,
                
                ai_entry_reason TEXT DEFAULT '',
                ai_exit_reason TEXT DEFAULT '',
                ai_score REAL DEFAULT 0,
                
                FOREIGN KEY (wallet_address) REFERENCES wallets(address)
            );
            
            -- Конфигурация бота
            CREATE TABLE IF NOT EXISTS bot_config (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            
            -- Мои позиции (скопированные сделки)
            CREATE TABLE IF NOT EXISTS my_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                original_trade_id INTEGER,
                token_mint TEXT NOT NULL,
                token_symbol TEXT DEFAULT '',
                entry_time TEXT NOT NULL,
                entry_price REAL DEFAULT 0,
                buy_amount_sol REAL DEFAULT 0,
                tokens_received REAL DEFAULT 0,
                exit_time TEXT DEFAULT '',
                exit_price REAL DEFAULT 0,
                pnl_sol REAL DEFAULT 0,
                pnl_percent REAL DEFAULT 0,
                is_open INTEGER DEFAULT 1,
                tx_signature TEXT DEFAULT '',
                FOREIGN KEY (original_trade_id) REFERENCES trades(id)
            );
            
            -- Индексы
            CREATE INDEX IF NOT EXISTS idx_trades_wallet ON trades(wallet_address);
            CREATE INDEX IF NOT EXISTS idx_trades_token ON trades(token_mint);
            CREATE INDEX IF NOT EXISTS idx_trades_open ON trades(is_open);
            CREATE INDEX IF NOT EXISTS idx_wallets_tracking ON wallets(is_tracking);
            CREATE INDEX IF NOT EXISTS idx_wallets_score ON wallets(smart_score DESC);
        """)
        await self._connection.commit()
        logger.info("[DB] Tables created")
    
    # ==================== WALLETS ====================
    
    async def add_wallet(self, address: str) -> Wallet:
        """Добавить кошелёк"""
        now = datetime.utcnow().isoformat()
        await self._connection.execute(
            """INSERT OR IGNORE INTO wallets (address, first_seen) VALUES (?, ?)""",
            (address, now)
        )
        await self._connection.commit()
        return await self.get_wallet(address)
    
    async def get_wallet(self, address: str) -> Optional[Wallet]:
        """Получить кошелёк по адресу"""
        cursor = await self._connection.execute(
            "SELECT * FROM wallets WHERE address = ?", (address,)
        )
        row = await cursor.fetchone()
        if row:
            return Wallet(**dict(row))
        return None
    
    async def update_wallet(self, wallet: Wallet):
        """Обновить кошелёк"""
        await self._connection.execute("""
            UPDATE wallets SET
                total_pnl = ?,
                winrate = ?,
                trades_count = ?,
                winning_trades = ?,
                smart_score = ?,
                is_tracking = ?,
                is_banned = ?,
                ban_reason = ?,
                last_trade = ?,
                metadata = ?
            WHERE address = ?
        """, (
            wallet.total_pnl,
            wallet.winrate,
            wallet.trades_count,
            wallet.winning_trades,
            wallet.smart_score,
            wallet.is_tracking,
            wallet.is_banned,
            wallet.ban_reason,
            wallet.last_trade,
            wallet.metadata,
            wallet.address
        ))
        await self._connection.commit()
    
    async def set_tracking(self, address: str, tracking: bool):
        """Включить/выключить отслеживание"""
        await self._connection.execute(
            "UPDATE wallets SET is_tracking = ? WHERE address = ?",
            (1 if tracking else 0, address)
        )
        await self._connection.commit()
    
    async def ban_wallet(self, address: str, reason: str):
        """Забанить кошелёк"""
        await self._connection.execute(
            "UPDATE wallets SET is_banned = 1, ban_reason = ? WHERE address = ?",
            (reason, address)
        )
        await self._connection.commit()
    
    async def get_tracked_wallets(self) -> List[Wallet]:
        """Получить все отслеживаемые кошельки"""
        cursor = await self._connection.execute(
            "SELECT * FROM wallets WHERE is_tracking = 1 AND is_banned = 0"
        )
        rows = await cursor.fetchall()
        return [Wallet(**dict(row)) for row in rows]
    
    async def get_top_wallets(self, limit: int = 20) -> List[Wallet]:
        """Получить топ кошельков по smart_score"""
        cursor = await self._connection.execute(
            """SELECT * FROM wallets 
               WHERE is_banned = 0 AND trades_count > 0
               ORDER BY smart_score DESC LIMIT ?""",
            (limit,)
        )
        rows = await cursor.fetchall()
        return [Wallet(**dict(row)) for row in rows]
    
    async def get_all_wallets(self) -> List[Wallet]:
        """Получить все кошельки"""
        cursor = await self._connection.execute("SELECT * FROM wallets")
        rows = await cursor.fetchall()
        return [Wallet(**dict(row)) for row in rows]
    
    # ==================== TRADES ====================
    
    async def add_trade(self, trade: Trade) -> int:
        """Добавить сделку"""
        cursor = await self._connection.execute("""
            INSERT INTO trades (
                wallet_address, token_mint, token_symbol,
                entry_time, entry_price, entry_mcap, entry_liquidity,
                buy_amount_sol, tokens_received, is_open
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            trade.wallet_address, trade.token_mint, trade.token_symbol,
            trade.entry_time, trade.entry_price, trade.entry_mcap, trade.entry_liquidity,
            trade.buy_amount_sol, trade.tokens_received, 1
        ))
        await self._connection.commit()
        return cursor.lastrowid
    
    async def close_trade(self, trade_id: int, exit_price: float, sell_amount_sol: float):
        """Закрыть сделку"""
        # Получаем сделку
        cursor = await self._connection.execute(
            "SELECT * FROM trades WHERE id = ?", (trade_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return
        
        trade = Trade(**dict(row))
        pnl_sol = sell_amount_sol - trade.buy_amount_sol
        pnl_percent = ((exit_price / trade.entry_price) - 1) * 100 if trade.entry_price > 0 else 0
        
        await self._connection.execute("""
            UPDATE trades SET
                exit_time = ?,
                exit_price = ?,
                sell_amount_sol = ?,
                pnl_sol = ?,
                pnl_percent = ?,
                is_open = 0
            WHERE id = ?
        """, (
            datetime.utcnow().isoformat(),
            exit_price,
            sell_amount_sol,
            pnl_sol,
            pnl_percent,
            trade_id
        ))
        await self._connection.commit()
    
    async def get_wallet_trades(self, wallet_address: str, limit: int = 100) -> List[Trade]:
        """Получить сделки кошелька"""
        cursor = await self._connection.execute(
            """SELECT * FROM trades 
               WHERE wallet_address = ? 
               ORDER BY entry_time DESC LIMIT ?""",
            (wallet_address, limit)
        )
        rows = await cursor.fetchall()
        return [Trade(**dict(row)) for row in rows]
    
    async def get_open_trades(self, wallet_address: str) -> List[Trade]:
        """Получить открытые сделки кошелька"""
        cursor = await self._connection.execute(
            "SELECT * FROM trades WHERE wallet_address = ? AND is_open = 1",
            (wallet_address,)
        )
        rows = await cursor.fetchall()
        return [Trade(**dict(row)) for row in rows]
    
    async def find_open_trade(self, wallet_address: str, token_mint: str) -> Optional[Trade]:
        """Найти открытую сделку по токену"""
        cursor = await self._connection.execute(
            """SELECT * FROM trades 
               WHERE wallet_address = ? AND token_mint = ? AND is_open = 1""",
            (wallet_address, token_mint)
        )
        row = await cursor.fetchone()
        if row:
            return Trade(**dict(row))
        return None
    
    async def update_trade_ai(self, trade_id: int, entry_reason: str, exit_reason: str, score: float):
        """Обновить AI анализ сделки"""
        await self._connection.execute("""
            UPDATE trades SET
                ai_entry_reason = ?,
                ai_exit_reason = ?,
                ai_score = ?
            WHERE id = ?
        """, (entry_reason, exit_reason, score, trade_id))
        await self._connection.commit()
    
    # ==================== MY POSITIONS ====================
    
    async def add_my_position(self, token_mint: str, token_symbol: str, 
                              buy_amount_sol: float, tokens_received: float,
                              entry_price: float, tx_signature: str,
                              original_trade_id: int = None) -> int:
        """Добавить мою позицию"""
        cursor = await self._connection.execute("""
            INSERT INTO my_positions (
                original_trade_id, token_mint, token_symbol,
                entry_time, entry_price, buy_amount_sol, tokens_received, tx_signature
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            original_trade_id, token_mint, token_symbol,
            datetime.utcnow().isoformat(), entry_price, buy_amount_sol, 
            tokens_received, tx_signature
        ))
        await self._connection.commit()
        return cursor.lastrowid
    
    async def close_my_position(self, position_id: int, exit_price: float, 
                                 sell_amount_sol: float, tx_signature: str):
        """Закрыть мою позицию"""
        cursor = await self._connection.execute(
            "SELECT * FROM my_positions WHERE id = ?", (position_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return
        
        pnl_sol = sell_amount_sol - row["buy_amount_sol"]
        pnl_percent = ((exit_price / row["entry_price"]) - 1) * 100 if row["entry_price"] > 0 else 0
        
        await self._connection.execute("""
            UPDATE my_positions SET
                exit_time = ?,
                exit_price = ?,
                pnl_sol = ?,
                pnl_percent = ?,
                is_open = 0
            WHERE id = ?
        """, (datetime.utcnow().isoformat(), exit_price, pnl_sol, pnl_percent, position_id))
        await self._connection.commit()
    
    async def get_my_open_positions(self) -> List[Dict]:
        """Получить мои открытые позиции"""
        cursor = await self._connection.execute(
            "SELECT * FROM my_positions WHERE is_open = 1"
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
    
    async def get_my_stats(self) -> Dict:
        """Получить статистику моих сделок"""
        cursor = await self._connection.execute("""
            SELECT 
                COUNT(*) as total_trades,
                SUM(CASE WHEN pnl_sol > 0 THEN 1 ELSE 0 END) as winning_trades,
                SUM(pnl_sol) as total_pnl,
                AVG(pnl_percent) as avg_pnl_percent
            FROM my_positions WHERE is_open = 0
        """)
        row = await cursor.fetchone()
        return dict(row) if row else {}
    
    # ==================== CONFIG ====================
    
    async def get_config(self, key: str, default: str = "") -> str:
        """Получить значение конфигурации"""
        cursor = await self._connection.execute(
            "SELECT value FROM bot_config WHERE key = ?", (key,)
        )
        row = await cursor.fetchone()
        return row["value"] if row else default
    
    async def set_config(self, key: str, value: str):
        """Установить значение конфигурации"""
        await self._connection.execute(
            "INSERT OR REPLACE INTO bot_config (key, value) VALUES (?, ?)",
            (key, value)
        )
        await self._connection.commit()


# Глобальный экземпляр
db = Database()
