package dev.vesper.phone;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.provider.Settings;

/**
 * Opens one of vesper's own pages on the laptop, then closes: the wrapper has no logic of its
 * own (E6). The icon opens the page; the assistant gesture and the Capture shortcut open the
 * capture box; the last shortcut opens the phone's battery settings, where the owner lets the
 * browser that shows vesper's notifications run unrestricted.
 */
public final class Open extends Activity {
    static final String CAPTURE = "dev.vesper.phone.CAPTURE";
    static final String BATTERY = "dev.vesper.phone.BATTERY";

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        String action = getIntent() == null ? null : getIntent().getAction();
        try {
            if (BATTERY.equals(action)) {
                startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
            } else {
                boolean capture = Intent.ACTION_ASSIST.equals(action) || CAPTURE.equals(action);
                startActivity(page(this, capture ? "capture" : ""));
            }
        } catch (ActivityNotFoundException ignored) {
            // No browser (or no battery settings screen): nothing to open, nothing to do.
        }
        finish();
    }

    /** The page's own address on the owner's tailnet, written in at build time. */
    static Intent page(android.content.Context context, String path) {
        Uri address = Uri.parse(context.getString(R.string.page) + path);
        return new Intent(Intent.ACTION_VIEW, address)
                .addCategory(Intent.CATEGORY_BROWSABLE)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
    }
}
