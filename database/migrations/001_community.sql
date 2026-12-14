CREATE TABLE IF NOT EXISTS users (
 id INT AUTO_INCREMENT PRIMARY KEY,
 email VARCHAR(254) NOT NULL UNIQUE,
 username VARCHAR(32) NOT NULL UNIQUE,
 password_hash VARCHAR(255) NOT NULL,
 verified BOOLEAN NOT NULL DEFAULT FALSE,
 suspended BOOLEAN NOT NULL DEFAULT FALSE,
 role ENUM('member','moderator','admin') NOT NULL DEFAULT 'member',
 session_version INT NOT NULL DEFAULT 0,
 created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
 last_seen DATETIME,
 profile JSON NOT NULL,
 avatar MEDIUMBLOB
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS account_tokens (
 digest CHAR(64) PRIMARY KEY,
 user_id INT NOT NULL,
 purpose ENUM('verify','reset') NOT NULL,
 expires_at DATETIME NOT NULL,
 UNIQUE KEY (user_id,purpose),
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS connections (
 low_id INT NOT NULL,
 high_id INT NOT NULL,
 requester INT NOT NULL,
 accepted BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY (low_id,high_id),
 KEY (high_id),
 FOREIGN KEY (low_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY (high_id) REFERENCES users(id) ON DELETE CASCADE,
 CHECK (low_id < high_id AND requester IN (low_id,high_id))
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS blocks (
 owner_id INT NOT NULL,
 target_id INT NOT NULL,
 PRIMARY KEY (owner_id,target_id),
 KEY (target_id),
 FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY (target_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS favorites (
 user_id INT NOT NULL,
 trail_id INT NOT NULL,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY (user_id,trail_id),
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY (trail_id) REFERENCES Trails(trail_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS trail_interactions (
 user_id INT NOT NULL,
 trail_id INT NOT NULL,
 viewed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY (user_id,trail_id),
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY (trail_id) REFERENCES Trails(trail_id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS trail_settings (
 trail_id INT PRIMARY KEY,
 archived BOOLEAN DEFAULT FALSE,
 image_url VARCHAR(500),
 category VARCHAR(80),
 featured BOOLEAN DEFAULT FALSE,
 FOREIGN KEY (trail_id) REFERENCES Trails(trail_id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS hiking_events (
 id INT AUTO_INCREMENT PRIMARY KEY,
 owner_id INT NOT NULL,
 trail_id INT NOT NULL,
 title VARCHAR(150) NOT NULL,
 starts_at DATETIME NOT NULL,
 visibility ENUM('public','friends') NOT NULL,
 approval BOOLEAN NOT NULL,
 capacity INT,
 state ENUM('open','closed','cancelled','completed','removed') NOT NULL DEFAULT 'open',
 details JSON NOT NULL,
 cover MEDIUMBLOB,
 featured BOOLEAN DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 KEY (visibility,state,starts_at),
 FOREIGN KEY (owner_id) REFERENCES users(id) ON DELETE CASCADE,
 FOREIGN KEY (trail_id) REFERENCES Trails(trail_id),
 CHECK (capacity IS NULL OR capacity > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS event_members (
 event_id INT NOT NULL,
 user_id INT NOT NULL,
 status ENUM('pending','accepted','declined') NOT NULL,
 PRIMARY KEY (event_id,user_id),
 KEY (user_id,status),
 FOREIGN KEY (event_id) REFERENCES hiking_events(id) ON DELETE CASCADE,
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS event_invitations (
 event_id INT NOT NULL,
 user_id INT NOT NULL,
 PRIMARY KEY(event_id,user_id),
 FOREIGN KEY (event_id) REFERENCES hiking_events(id) ON DELETE CASCADE,
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS post_comments (
 id INT AUTO_INCREMENT PRIMARY KEY,
 event_id INT NOT NULL,
 user_id INT NOT NULL,
 body VARCHAR(1500) NOT NULL,
 hidden BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY (event_id) REFERENCES hiking_events(id) ON DELETE CASCADE,
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS post_likes (
 event_id INT NOT NULL,
 user_id INT NOT NULL,
 PRIMARY KEY(event_id,user_id),
 FOREIGN KEY (event_id) REFERENCES hiking_events(id) ON DELETE CASCADE,
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS notifications (
 id INT AUTO_INCREMENT PRIMARY KEY,
 user_id INT NOT NULL,
 kind VARCHAR(32) NOT NULL,
 message VARCHAR(255) NOT NULL,
 seen BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 KEY (user_id,seen,id),
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS reminders (
 event_id INT NOT NULL,
 user_id INT NOT NULL,
 starts_at DATETIME NOT NULL,
 PRIMARY KEY(event_id,user_id,starts_at),
 FOREIGN KEY (event_id) REFERENCES hiking_events(id) ON DELETE CASCADE,
 FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS reports (
 id INT AUTO_INCREMENT PRIMARY KEY,
 reporter INT,
 kind ENUM('user','event','comment') NOT NULL,
 target INT NOT NULL,
 reason VARCHAR(1000) NOT NULL,
 resolved BOOLEAN DEFAULT FALSE,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 KEY (resolved,id),
 FOREIGN KEY (reporter) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS admin_audit (
 id INT AUTO_INCREMENT PRIMARY KEY,
 actor INT,
 action VARCHAR(80) NOT NULL,
 target INT,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY (actor) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS community_settings (
 name VARCHAR(40) PRIMARY KEY,
 value TEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS rate_limits (
 bucket CHAR(64) NOT NULL,
 window_id BIGINT NOT NULL,
 attempts INT NOT NULL,
 expires_at BIGINT NOT NULL,
 PRIMARY KEY(bucket,window_id),
 KEY (expires_at)
) ENGINE=InnoDB;
