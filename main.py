"""
SOL SOLUTIONS - Main Entry Point
AI-powered Solana Copy Trading Bot
"""
import asyncio
import logging
import signal
import sys

from config import LOG_LEVEL
from database import db
from wallet import wallet_manager
from collector import collector
from jupiter import jupiter
from trader import copy_trader
from telegram_bot import telegram_bot
from discovery import discovery
from autopilot import autopilot

# Настройка логирования
logging.basicConfig(
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    level=getattr(logging, LOG_LEVEL),
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)

logger = logging.getLogger(__name__)


async def init_all():
    """Инициализация всех компонентов"""
    logger.info("=" * 50)
    logger.info("🚀 SOL SOLUTIONS - Starting...")
    logger.info("=" * 50)
    
    # 1. База данных
    logger.info("[1/6] Connecting to database...")
    await db.connect()
    
    # 2. Кошелёк
    logger.info("[2/6] Initializing wallet...")
    await wallet_manager.init()
    balance = await wallet_manager.get_balance()
    logger.info(f"[2/6] Wallet: {wallet_manager.address}")
    logger.info(f"[2/6] Balance: {balance:.4f} SOL")
    
    # 3. Jupiter
    logger.info("[3/6] Initializing Jupiter...")
    await jupiter.init()
    
    # 4. Data Collector
    logger.info("[4/6] Initializing data collector...")
    await collector.init()
    
    # 5. Copy Trader
    logger.info("[5/7] Initializing copy trader...")
    await copy_trader.init()
    
    # 6. Discovery
    logger.info("[6/7] Initializing wallet discovery...")
    await discovery.init()
    
    # 7. Telegram Bot
    logger.info("[7/7] Initializing Telegram bot...")
    await telegram_bot.init()
    
    logger.info("=" * 50)
    logger.info("✅ All components initialized!")
    logger.info("=" * 50)


async def shutdown():
    """Graceful shutdown"""
    logger.info("Shutting down...")
    
    await autopilot.stop()
    await copy_trader.stop()
    await telegram_bot.stop()
    await discovery.close()
    await collector.close()
    await jupiter.close()
    await wallet_manager.close()
    await db.close()
    
    logger.info("Goodbye! 👋")


async def main():
    """Главная функция"""
    # Инициализация
    await init_all()
    
    # Запускаем Telegram бот
    await telegram_bot.start()
    
    # Держим процесс живым
    logger.info("Bot is running. Press Ctrl+C to stop.")
    
    try:
        # Бесконечный цикл для поддержания работы
        while True:
            await asyncio.sleep(1)
    except asyncio.CancelledError:
        pass
    finally:
        await shutdown()


def handle_signal(signum, frame):
    """Обработчик сигналов"""
    logger.info(f"Received signal {signum}")
    sys.exit(0)


if __name__ == "__main__":
    # Обработка сигналов для graceful shutdown
    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)
