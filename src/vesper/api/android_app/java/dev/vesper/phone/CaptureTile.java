package dev.vesper.phone;

import android.app.PendingIntent;
import android.content.Intent;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;

/**
 * The quick settings tile: a tap opens vesper's capture box. On a locked phone the phone asks
 * to be unlocked first, so the tile never shows the owner's page to whoever holds the phone.
 */
public final class CaptureTile extends TileService {
    @Override
    public void onStartListening() {
        Tile tile = getQsTile();
        if (tile != null) {
            tile.setState(Tile.STATE_INACTIVE);
            tile.updateTile();
        }
    }

    @Override
    public void onClick() {
        if (isLocked()) {
            unlockAndRun(this::open);
        } else {
            open();
        }
    }

    private void open() {
        Intent capture = Open.page(this, "capture");
        if (Build.VERSION.SDK_INT >= 34) {
            startActivityAndCollapse(PendingIntent.getActivity(
                    this, 0, capture, PendingIntent.FLAG_IMMUTABLE));
        } else {
            startActivityAndCollapse(capture);
        }
    }
}
