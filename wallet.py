"""
SOL SOLUTIONS - Wallet Manager
Создание и управление Solana кошельком
"""
import os
import base64
import logging
from typing import Optional, Tuple

from solders.keypair import Keypair
from solders.pubkey import Pubkey
from solana.rpc.async_api import AsyncClient
from cryptography.fernet import Fernet

from config import HELIUS_RPC_URL, ENCRYPTION_KEY
from database import db

logger = logging.getLogger(__name__)


class WalletManager:
    """Менеджер Solana кошелька"""
    
    def __init__(self):
        self._keypair: Optional[Keypair] = None
        self._fernet: Optional[Fernet] = None
        self._rpc: Optional[AsyncClient] = None
    
    async def init(self):
        """Инициализация"""
        # Получаем или создаём ключ шифрования
        encryption_key = ENCRYPTION_KEY
        if not encryption_key:
            encryption_key = await self._get_or_create_encryption_key()
        
        self._fernet = Fernet(encryption_key.encode())
        
        # Получаем или создаём кошелёк
        encrypted_key = await db.get_config("wallet_private_key")
        if encrypted_key:
            self._keypair = self._decrypt_keypair(encrypted_key)
            logger.info(f"[WALLET] Loaded existing wallet: {self.address}")
        else:
            self._keypair = await self._create_new_wallet()
            logger.info(f"[WALLET] Created new wallet: {self.address}")
        
        # RPC клиент
        self._rpc = AsyncClient(HELIUS_RPC_URL)
    
    async def _get_or_create_encryption_key(self) -> str:
        """Получить или создать ключ шифрования"""
        key = await db.get_config("encryption_key")
        if not key:
            key = Fernet.generate_key().decode()
            await db.set_config("encryption_key", key)
            logger.info("[WALLET] Generated new encryption key")
        return key
    
    async def _create_new_wallet(self) -> Keypair:
        """Создать новый кошелёк"""
        keypair = Keypair()
        
        # Шифруем и сохраняем
        encrypted = self._encrypt_keypair(keypair)
        await db.set_config("wallet_private_key", encrypted)
        await db.set_config("wallet_address", str(keypair.pubkey()))
        
        return keypair
    
    def _encrypt_keypair(self, keypair: Keypair) -> str:
        """Зашифровать keypair"""
        private_key_bytes = bytes(keypair)
        encrypted = self._fernet.encrypt(private_key_bytes)
        return base64.b64encode(encrypted).decode()
    
    def _decrypt_keypair(self, encrypted: str) -> Keypair:
        """Расшифровать keypair"""
        encrypted_bytes = base64.b64decode(encrypted.encode())
        decrypted = self._fernet.decrypt(encrypted_bytes)
        return Keypair.from_bytes(decrypted)
    
    @property
    def address(self) -> str:
        """Публичный адрес кошелька"""
        if self._keypair:
            return str(self._keypair.pubkey())
        return ""
    
    @property
    def pubkey(self) -> Pubkey:
        """Публичный ключ"""
        return self._keypair.pubkey()
    
    @property
    def keypair(self) -> Keypair:
        """Keypair для подписи транзакций"""
        return self._keypair
    
    async def get_balance(self) -> float:
        """Получить баланс SOL"""
        try:
            resp = await self._rpc.get_balance(self.pubkey)
            if resp.value:
                return resp.value / 1e9  # lamports to SOL
        except Exception as e:
            logger.error(f"[WALLET] Error getting balance: {e}")
        return 0.0
    
    async def get_token_balance(self, token_mint: str) -> float:
        """Получить баланс токена"""
        try:
            from solders.pubkey import Pubkey
            mint = Pubkey.from_string(token_mint)
            
            resp = await self._rpc.get_token_accounts_by_owner_json_parsed(
                self.pubkey,
                {"mint": mint}
            )
            
            if resp.value:
                for account in resp.value:
                    info = account.account.data.parsed["info"]
                    if info["mint"] == token_mint:
                        return float(info["tokenAmount"]["uiAmount"] or 0)
        except Exception as e:
            logger.error(f"[WALLET] Error getting token balance: {e}")
        return 0.0
    
    async def get_all_token_balances(self) -> dict:
        """Получить балансы всех токенов"""
        balances = {}
        try:
            resp = await self._rpc.get_token_accounts_by_owner_json_parsed(
                self.pubkey,
                {"programId": Pubkey.from_string("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA")}
            )
            
            if resp.value:
                for account in resp.value:
                    info = account.account.data.parsed["info"]
                    mint = info["mint"]
                    amount = float(info["tokenAmount"]["uiAmount"] or 0)
                    if amount > 0:
                        balances[mint] = amount
        except Exception as e:
            logger.error(f"[WALLET] Error getting all token balances: {e}")
        
        return balances
    
    async def close(self):
        """Закрыть соединение"""
        if self._rpc:
            await self._rpc.close()


# Глобальный экземпляр
wallet_manager = WalletManager()
