from sqlalchemy import Column, String, Date, Float, BigInteger, Integer, Index, DateTime, func
from sqlalchemy.orm import DeclarativeBase

# 定义 SQLAlchemy 的基础模型类，所有数据库表的模型都将继承自这个类。
class Base(DeclarativeBase):
    pass


class StockBasic(Base):
    """股票基础信息"""
    __tablename__ = "stock_basic"

    code = Column(String(10), primary_key=True, comment="股票代码，如 000001")
    name = Column(String(50), comment="股票名称")
    industry = Column(String(50), comment="所属行业（申万一级）")
    listed_date = Column(Date, comment="上市日期")


class StockDaily(Base):
    """日线行情"""
    __tablename__ = "stock_daily"

    code = Column(String(10), primary_key=True, comment="股票代码")
    trade_date = Column(Date, primary_key=True, comment="交易日期")
    open = Column(Float, comment="开盘价")
    high = Column(Float, comment="最高价")
    low = Column(Float, comment="最低价")
    close = Column(Float, comment="收盘价")
    volume = Column(BigInteger, comment="成交量（股）")
    amount = Column(BigInteger, comment="成交额（元）")
    amplitude = Column(Float, comment="振幅 %")
    pct_change = Column(Float, comment="涨跌幅 %")
    change = Column(Float, comment="涨跌额")
    turnover = Column(Float, comment="换手率 %")

    __table_args__ = (
        Index("idx_code_date", "code", "trade_date"),
        Index("idx_date", "trade_date"),
    )


class StockFinancialIndicator(Base):
    """核心财务指标（按报告期）"""
    __tablename__ = "stock_financial_indicator"

    code = Column(String(10), primary_key=True, comment="股票代码")
    report_date = Column(Date, primary_key=True, comment="报告期")
    report_type = Column(String(10), comment="报告类型（一季报/中报/三季报/年报）")
    eps = Column(Float, comment="每股收益（元）")
    bps = Column(Float, comment="每股净资产（元）")
    roe = Column(Float, comment="净资产收益率 ROE (%)")
    roa = Column(Float, comment="总资产收益率 ROA (%)")
    gross_margin = Column(Float, comment="毛利率 (%)")
    net_margin = Column(Float, comment="净利率 (%)")
    revenue = Column(Float, comment="营业收入（元）")
    revenue_yoy = Column(Float, comment="营业收入同比增长 (%)")
    net_profit = Column(Float, comment="归母净利润（元）")
    net_profit_yoy = Column(Float, comment="归母净利润同比增长 (%)")
    debt_ratio = Column(Float, comment="资产负债率 (%)")
    current_ratio = Column(Float, comment="流动比率")
    total_assets = Column(Float, comment="总资产（元）")
    total_equity = Column(Float, comment="股东权益（元）")
    fetch_time = Column(Integer, comment="数据拉取时间戳")

    __table_args__ = (
        Index("idx_fi_code", "code"),
        Index("idx_fi_date", "report_date"),
    )


class FavoriteStock(Base):
    """收藏夹"""
    __tablename__ = "favorite_stocks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(10), nullable=False, unique=True, comment="股票代码")
    name = Column(String(50), comment="股票名称（冗余存储）")
    created_at = Column(DateTime, server_default=func.now(), comment="收藏时间")
