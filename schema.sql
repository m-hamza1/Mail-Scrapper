
CREATE TABLE IF NOT EXISTS email_records (
    id              INT AUTO_INCREMENT PRIMARY KEY,
    message_id      VARCHAR(255) NOT NULL,
    model           TEXT,
    price           TEXT,
    condition       TEXT,
    location        TEXT,
    contact         TEXT,
    image_path      TEXT,
    source          VARCHAR(50),          -- 'body' | 'excel' | 'image' | 'none'
    status          VARCHAR(50) DEFAULT 'processed',  -- 'processed' | 'failed'
    error_message   TEXT,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT uq_email_records_message_id UNIQUE (message_id)
);

-- Index for fast duplicate lookups
CREATE INDEX IF NOT EXISTS idx_email_records_message_id ON email_records (message_id);

-- Index for filtering by status
CREATE INDEX IF NOT EXISTS idx_email_records_status ON email_records (status);

-- Index for time-based queries
CREATE INDEX IF NOT EXISTS idx_email_records_created_at ON email_records (created_at DESC);


-- Table to store all images for each email
CREATE TABLE IF NOT EXISTS email_images (
    id INT AUTO_INCREMENT PRIMARY KEY,
    email_record_id INT NOT NULL,
    image_data LONGBLOB NOT NULL,
    filename VARCHAR(255),
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (email_record_id) REFERENCES email_records(id) ON DELETE CASCADE
);
