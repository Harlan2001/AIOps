"""仅供管理员显式初始化，重复执行不重置账号或重新授权。"""

from getpass import getpass

from ai_ops.application.access import encode
from ai_ops.store.workspace import audit, grant_user, transaction

TABLES = {
    "login": """user_id BIGINT PRIMARY KEY,pass_hash VARCHAR(200) NOT NULL,
        version INT NOT NULL DEFAULT 1,must_change BOOLEAN NOT NULL DEFAULT TRUE,
        is_admin BOOLEAN NOT NULL DEFAULT FALSE, FOREIGN KEY(user_id) REFERENCES aiops_user(id)""",
    "thread": """conversation_id BIGINT PRIMARY KEY, owner BIGINT NOT NULL, environment_id BIGINT NOT NULL,
        client_id VARCHAR(80) NOT NULL, revision INT NOT NULL, snapshot JSON NOT NULL,
        hidden BOOLEAN NOT NULL DEFAULT FALSE, UNIQUE(owner,environment_id,client_id),
        FOREIGN KEY(conversation_id) REFERENCES aiops_conversation(id)""",
}


def install(cur, tables):
    for key, columns in tables.items():
        cur.execute(
            f"CREATE TABLE IF NOT EXISTS aiops_{key} ({columns}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin"
        )


def bootstrap(password):
    with transaction() as cur:
        install(cur, TABLES)
        cur.execute("SELECT user_id FROM aiops_login LIMIT 1")
        if cur.fetchone():
            return False
        if not password:
            raise ValueError("需要初始密码")
        cur.execute("UPDATE aiops_platform SET enabled=1 WHERE code IN ('dimple','iquant')")
        cur.execute("""INSERT INTO aiops_environment(platform_id,code,enabled)
          SELECT id,'intranet',1 FROM aiops_platform WHERE code IN ('dimple','iquant')""")
        uid = grant_user(cur, "admin", encode(password), ["dimple", "iquant"], True)
        audit(cur, uid, "bootstrap")
        return True


if __name__ == "__main__":
    bootstrap(getpass("管理员初始密码（不回显） "))
