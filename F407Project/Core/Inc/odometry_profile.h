#ifndef ODOMETRY_PROFILE_H
#define ODOMETRY_PROFILE_H
/* CAR_V4 URDF f27a6bc1: front 233.18 mm, rear 235.40 mm.
 * Ordinary four-wheel skid steer; geometric baseline, NOT slip calibration.
 * User confirmed 65 mm / 1:1 and commissioned DIR [0,0,1,1].
 * Stored in application Flash, survives reboot. Runtime CMD40/60 is RAM-only.
 * No driving permission is granted by this read-only measurement profile. */
#define ODOM_PROFILE_TRACK_M .23429f
#define ODOM_PROFILE_DIAMETER_M .065f
#define ODOM_PROFILE_RATIO 1.0f
#define ODOM_PROFILE_SIGNS {1,1,-1,-1}
#endif
