package in.vedassync.vpntest;

import android.app.Activity;
import android.os.Bundle;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/** Throwaway Hey Vini VPN test: one button, one GET to the tailnet hello page, shows the result and the time. Deleted after the test. */
public class Main extends Activity {
  static final String URL_TS = "http://vol1-home.tail3fa118.ts.net:8398/";
  TextView out;
  @Override protected void onCreate(Bundle b) {
    super.onCreate(b);
    LinearLayout l = new LinearLayout(this);
    l.setOrientation(LinearLayout.VERTICAL);
    l.setPadding(30, 40, 30, 20);
    Button go = new Button(this);
    go.setText("Test Vini link");
    out = new TextView(this);
    out.setTextSize(13);
    out.setText("Press the button");
    l.addView(go);
    l.addView(out);
    setContentView(l);
    go.setOnClickListener(v -> run());
  }
  void run() {
    out.setText("Trying...");
    new Thread(() -> {
      long t0 = System.currentTimeMillis();
      String r;
      try {
        HttpURLConnection c = (HttpURLConnection) new URL(URL_TS).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(8000);
        BufferedReader br = new BufferedReader(new InputStreamReader(c.getInputStream()));
        r = "OK: " + br.readLine() + "\n" + (System.currentTimeMillis() - t0) + " ms";
      } catch (Exception e) {
        r = "FAIL: " + e.getClass().getSimpleName() + "\n" + (System.currentTimeMillis() - t0) + " ms";
      }
      final String s = r;
      runOnUiThread(() -> out.setText(s));
    }).start();
  }
}
