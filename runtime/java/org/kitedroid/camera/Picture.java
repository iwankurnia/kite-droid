package org.kitedroid.camera;

/**
 * A picture from the camera, which is there only while its receiver is being called.
 *
 * @param ns when it was taken, in {@code System.nanoTime()}'s count
 */
record Picture(long handle, int width, int height, long ns) {}
