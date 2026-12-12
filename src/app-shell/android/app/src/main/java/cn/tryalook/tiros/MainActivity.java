package cn.tryalook.tiros;

import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.webkit.WebView;
import androidx.activity.OnBackPressedCallback;
import com.getcapacitor.BridgeActivity;

/**
 * Tiros 外壳：页面全部来自 https://tiro.tryalook.cn（远程 URL 模式），这里只补三件原生的事：
 * 1. 返回键：网页能后退就后退（Tiros 前端用 history 管理二级页和弹层），到根页面就退到桌面；
 * 2. 深度链接：从 https://tiro.tryalook.cn/... 打开 App 时，直接加载那个地址；
 * 3. 外链交给系统浏览器：Capacitor 默认行为（非 tiro.tryalook.cn 的地址会用系统浏览器打开）。
 */
public class MainActivity extends BridgeActivity {

    private static final String HOST = "tiro.tryalook.cn";

    @Override
    public void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                WebView web = bridge != null ? bridge.getWebView() : null;
                if (web != null && web.canGoBack()) {
                    web.goBack();
                } else {
                    moveTaskToBack(true);
                }
            }
        });
        openDeepLink(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        openDeepLink(intent);
    }

    private void openDeepLink(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) return;
        final Uri uri = intent.getData();
        if (uri == null || !"https".equals(uri.getScheme()) || !HOST.equals(uri.getHost())) return;
        if (bridge == null || bridge.getWebView() == null) return;
        final WebView web = bridge.getWebView();
        web.post(() -> web.loadUrl(uri.toString()));
    }
}
