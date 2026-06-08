import yaml 
from pathlib import Path
# sqlalchemy 是一个流行的 Python ORM（对象映射关系） 库，它提供了一个
# 高层次的抽象来处理数据库操作，使得开发者可以使用 Python 对象来表示数据库中的表和记录，
# 而不需要直接编写 SQL 语句。
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

_config_path = Path(__file__).parent.parent.parent / "config.yaml"

# 从 config.yaml 文件中加载数据库连接配置，返回一个字典。
def _load_config():
    with open(_config_path) as f:
        return yaml.safe_load(f)

# 从配置字典中提取数据库连接信息，并构建 SQLAlchemy 的数据库 URL字符串。
# mysql+pymysql://user:password@host:port
def _build_url(cfg: dict) -> str:
    from urllib.parse import quote_plus
    c = cfg["mysql"]

    # 对密码进行 URL 编码以处理特殊字符（如果密码为空则不编码）
    pwd = quote_plus(c["password"]) if c.get("password") else ""
    return f"mysql+pymysql://{c['user']}:{pwd}@{c['host']}:{c['port']}/{c['database']}"


_engine = None
_SessionLocal = None

# 获取数据库引擎（单例模式）
def _get_engine():
    global _engine
    if _engine is None:
        cfg = _load_config()
        # create_engine 函数创建一个 SQLAlchemy 引擎对象，连接到 MySQL 数据库。
        # 它使用了连接池来管理数据库连接，并设置了 pool_size 和 pool_recycle 参数来优化连接的性能和稳定性。
        _engine = create_engine(_build_url(cfg), pool_size=5, pool_recycle=3600)
    return _engine

# 获取数据库 session（单例模式）
def SessionLocal():
    global _SessionLocal
    if _SessionLocal is None:
        # 绑定引擎创建的 sessionmaker 类，这个类可以用来创建数据库会话（session）对象。
        _SessionLocal = sessionmaker(bind=_get_engine())
    return _SessionLocal()


def get_session():
    """获取数据库 session（context manager）"""
    # 调用 SessionLocal 工厂函数，创建一个新的数据库会话对象 s。
    # 这个会话代表了与数据库的一次交互连接
    s = SessionLocal()
    try:
        # 是生成器，它的作用可以通俗地理解为：“暂停并交出控制权”。
        # 当 with 块结束后，会自动调用 __exit__ 方法，并释放资源。
        # 相当于把这个会话对象s变为阳痿，外部不能一次性调用得到返回值
        yield s
    finally:
        s.close()


def setup_mysql_user():
    """验证 MySQL 连接和数据库是否就绪"""
    from urllib.parse import quote_plus

    cfg = _load_config()
    c = cfg["mysql"]
    pwd = c.get("password", "")
    encoded_pwd = quote_plus(pwd) if pwd else ""
    base_url = f"mysql+pymysql://{c['user']}:{encoded_pwd}@{c['host']}:{c['port']}/{c['database']}"

    engine = create_engine(base_url)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        print(f"[setup] 用户 {c['user']} 连接数据库 {c['database']} 验证通过")
    finally:
        engine.dispose()


def init_db():
    """创建所有表"""
    from .models import Base
    # Base.metadata.create_all() 方法会根据定义的模型类在数据库中创建相应的表结构。
    Base.metadata.create_all(_get_engine())
    print("[init_db] 所有表创建完成")
