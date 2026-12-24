"""现场观测与后续巡检表。显式执行，不在应用启动时自动建表。"""

from ai_ops.ops.workspace_schema import install
from ai_ops.store.workspace import transaction

TABLES = {
    "monitor_watch": """owner BIGINT NOT NULL,env BIGINT NOT NULL,service VARCHAR(128) NOT NULL,
      group_key CHAR(64) NOT NULL DEFAULT '',example_id BIGINT,
      PRIMARY KEY(owner,env,service,group_key),
      FOREIGN KEY(owner) REFERENCES aiops_user(id),FOREIGN KEY(env) REFERENCES aiops_environment(id)""",
    "patrol": """id BIGINT AUTO_INCREMENT PRIMARY KEY, env BIGINT NOT NULL,owner BIGINT NOT NULL,
      phase VARCHAR(12) NOT NULL, mode VARCHAR(12) NOT NULL,due DATETIME NOT NULL,started DATETIME(6),
      finished DATETIME(6),state VARCHAR(20) NOT NULL,evidence JSON,INDEX(env,due),INDEX(state,due),
      FOREIGN KEY(env) REFERENCES aiops_environment(id),FOREIGN KEY(owner) REFERENCES aiops_user(id)""",
    "incident": """id BIGINT AUTO_INCREMENT PRIMARY KEY,env BIGINT NOT NULL,metric VARCHAR(64) NOT NULL,
      title VARCHAR(128) NOT NULL,opened DATETIME(6) NOT NULL,seen DATETIME(6) NOT NULL,closed DATETIME(6),
      hits INT NOT NULL DEFAULT 1,handler BIGINT,ack_at DATETIME,handled_at DATETIME,muted_until DATETIME,
      urgent BOOLEAN NOT NULL DEFAULT FALSE,revision INT NOT NULL DEFAULT 1,evidence JSON NOT NULL,
      INDEX(env,metric,id),FOREIGN KEY(env) REFERENCES aiops_environment(id)""",
    "handling": """id BIGINT AUTO_INCREMENT PRIMARY KEY,incident BIGINT NOT NULL,actor BIGINT NOT NULL,
      operation VARCHAR(16) NOT NULL,note TEXT NOT NULL,at_time DATETIME NOT NULL,
      FOREIGN KEY(incident) REFERENCES aiops_incident(id),FOREIGN KEY(actor) REFERENCES aiops_user(id)""",
    "observation": """id BIGINT AUTO_INCREMENT PRIMARY KEY,env BIGINT NOT NULL,day DATE NOT NULL,
    source VARCHAR(40) NOT NULL,service VARCHAR(128) NOT NULL,event_key CHAR(64) NOT NULL,
    group_key CHAR(64) NOT NULL,trace CHAR(64),occurred VARCHAR(32),summary TEXT NOT NULL,
    collected DATETIME NOT NULL,UNIQUE(env,day,event_key),INDEX(env,day,group_key),INDEX(env,day,trace),
    FOREIGN KEY(env) REFERENCES aiops_environment(id)""",
    "sample": """id BIGINT AUTO_INCREMENT PRIMARY KEY,env BIGINT NOT NULL,day DATE NOT NULL,
    checked DATETIME NOT NULL,details JSON NOT NULL,added INT NOT NULL,INDEX(env,day,id),
    FOREIGN KEY(env) REFERENCES aiops_environment(id)""",
}


def migrate():
    with transaction() as cur:
        install(cur, TABLES)


if __name__ == "__main__":
    migrate()
