"""收藏夹模块 — 提供收藏/取消/列表操作"""

from app.db import get_session, StockBasic, FavoriteStock
from sqlalchemy import desc


def add_favorite(code: str) -> bool:
    """添加收藏，自动从 stock_basic 查 name。已存在则静默忽略。返回是否新增。"""
    with next(get_session()) as s:
        existing = s.query(FavoriteStock).filter(FavoriteStock.code == code).first()
        if existing:
            return False

        stock = s.query(StockBasic).filter(StockBasic.code == code).first()
        if not stock:
            return False

        fav = FavoriteStock(code=code, name=stock.name)
        s.add(fav)
        s.commit()
        return True


def remove_favorite(code: str) -> bool:
    """取消收藏。返回是否实际删除了记录。"""
    with next(get_session()) as s:
        fav = s.query(FavoriteStock).filter(FavoriteStock.code == code).first()
        if not fav:
            return False
        s.delete(fav)
        s.commit()
        return True


def list_favorites() -> list[dict]:
    """返回收藏列表，按收藏时间倒序。"""
    with next(get_session()) as s:
        rows = (
            s.query(FavoriteStock)
            .order_by(desc(FavoriteStock.created_at))
            .all()
        )
    return [
        {"code": r.code, "name": r.name, "created_at": r.created_at}
        for r in rows
    ]


def is_favorited(code: str) -> bool:
    """检查某只股票是否已收藏。"""
    with next(get_session()) as s:
        return s.query(FavoriteStock).filter(FavoriteStock.code == code).first() is not None
