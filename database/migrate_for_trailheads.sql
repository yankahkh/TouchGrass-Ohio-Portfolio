-- One-time migration for an existing touchgrass_ohio_v2 database.
-- This keeps the project at five tables by generalizing TrailSegments
-- into TrailFeatures, which stores both line segments and point trailheads.

USE touchgrass_ohio_v2;

RENAME TABLE TrailSegments TO TrailFeatures;

ALTER TABLE TrailFeatures
    CHANGE COLUMN segment_id feature_id INT NOT NULL AUTO_INCREMENT,
    DROP INDEX odnr_objectid,
    ADD COLUMN feature_type ENUM('segment', 'trailhead') NOT NULL DEFAULT 'segment' AFTER feature_id,
    ADD COLUMN park_id INT NULL AFTER trail_id,
    ADD COLUMN feature_name VARCHAR(255) NULL AFTER activity_id,
    ADD COLUMN latitude DECIMAL(10, 7) NULL AFTER feature_name,
    ADD COLUMN longitude DECIMAL(10, 7) NULL AFTER latitude,
    ADD UNIQUE KEY unique_feature_source (feature_type, odnr_objectid),
    ADD KEY idx_feature_park (park_id),
    ADD CONSTRAINT fk_trailfeatures_park
        FOREIGN KEY (park_id) REFERENCES Parks(park_id);
