package com.quantumquadtrees.console

import android.Manifest.permission.POST_NOTIFICATIONS
import android.Manifest.permission.RECORD_AUDIO
import android.annotation.SuppressLint
import android.app.Activity
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.view.View
import android.view.WindowInsets
import android.webkit.CookieManager
import android.webkit.PermissionRequest
import android.webkit.PermissionRequest.RESOURCE_AUDIO_CAPTURE
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import org.json.JSONArray
import java.io.IOException
import kotlin.concurrent.thread

private const val SITE = BuildConfig.SITE
private const val SWITCH_HOME = "com.quantumquadtrees.console.SWITCH_HOME"
private const val MICROPHONE = 1
private const val FILES = 2
private const val LET_INSTALL = 3
private const val NOTIFICATIONS = 4
private const val LOOK_EVERY_MS = 60 * 60 * 1000L

/** The house, in a window of its own: Console's site, with what a browser tab can't do around it. */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private lateinit var panel: View
    private var signIn: SignIn? = null
    private var lost = false // the last page didn't load
    private var entering = false // a new sign-in: what came before isn't there to go back to
    private var looked = 0L // when it last looked for a new version of itself
    private var updating = false
    private var joined = false // the house knows this phone, or has been asked to
    private var microphone: PermissionRequest? = null
    private var files: ValueCallback<Array<Uri>>? = null

    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = runOnUiThread { if (lost) open() }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        setContentView(R.layout.main)
        web = findViewById(R.id.web)
        panel = findViewById(R.id.panel)
        clearOfBars(findViewById(R.id.root))
        web.setBackgroundColor(getColor(R.color.bg))
        web.settings.run {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            mediaPlaybackRequiresUserGesture = false // replies are spoken when they're ready, not at a tap
            javaScriptCanOpenWindowsAutomatically = true // they open in the browser (Place.BROWSER)
        }
        web.webViewClient = Pages()
        web.webChromeClient = Asks()
        web.setDownloadListener { address, _, _, _, _ ->
            if (address.startsWith("http")) browse(address) else say(R.string.no_download)
        }
        findViewById<Button>(R.id.update_go).setOnClickListener { update() }
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(network)
        when {
            saved == null && intent.action == SWITCH_HOME -> signIn()
            saved == null || web.restoreState(saved) == null -> open()
        }
    }

    override fun onSaveInstanceState(out: Bundle) {
        super.onSaveInstanceState(out)
        web.saveState(out)
    }

    override fun onResume() {
        super.onResume()
        val now = SystemClock.elapsedRealtime()
        if (updating || (looked != 0L && now - looked < LOOK_EVERY_MS)) return
        looked = now
        thread {
            val waiting = Updates.waiting()
            runOnUiThread { if (!updating) offer(R.string.update_ready, waiting) }
        }
    }

    override fun onDestroy() {
        Updates.stopped = null
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(network)
        signIn?.close()
        web.destroy()
        super.onDestroy()
    }

    @Deprecated("The way back through the house's own pages")
    override fun onBackPressed() {
        if (panel.visibility != View.VISIBLE && web.canGoBack()) web.goBack() else moveTaskToBack(true)
    }

    /** Android draws apps under its bars and the keyboard. The house's pages expect a window clear of them. */
    private fun clearOfBars(root: View) {
        if (Build.VERSION.SDK_INT < 30) return // there Android keeps them apart itself
        root.setOnApplyWindowInsetsListener { view, insets ->
            val taken = insets.getInsets(
                WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout() or WindowInsets.Type.ime(),
            )
            view.setPadding(taken.left, taken.top, taken.right, taken.bottom)
            WindowInsets.CONSUMED
        }
    }

    private fun open() {
        lost = false
        web.loadUrl(intent.getStringExtra(TO)?.let(::inTheHouse) ?: "$SITE/")
        intent.removeExtra(TO)
    }

    /** A notification was tapped while the app was there. */
    override fun onNewIntent(new: Intent) {
        super.onNewIntent(new)
        intent = new
        if (new.hasExtra(TO) && signIn == null) open()
    }

    /** Where a notification leads, when that's a page of the house. */
    private fun inTheHouse(to: String): String? =
        (if (to.startsWith("/")) SITE + to else to).takeIf { placeOf(it, SITE) == Place.HOUSE }

    /** The house may notify this phone, once its person lets it. Android asks them; no is remembered there. */
    private fun join() {
        if (joined) return
        joined = true
        if (!getSystemService(NotificationManager::class.java).areNotificationsEnabled()) {
            if (Build.VERSION.SDK_INT >= 33 && Push.possible(this)) requestPermissions(arrayOf(POST_NOTIFICATIONS), NOTIFICATIONS)
            return
        }
        web.evaluateJavascript("localStorage.getItem('hassTokens')") { kept ->
            val tokens = JSONArray("[$kept]").optString(0)
            if (tokens.startsWith("{")) thread { Push.join(applicationContext, tokens) } else joined = false
        }
    }

    private fun signIn() {
        signIn?.close()
        val mine = try { SignIn(SITE) } catch (e: IOException) { return failed(R.string.refused_why) }
        signIn = mine
        show(R.string.signing_in, R.string.signing_in_why, R.string.again, ::signIn)
        thread {
            val ended: () -> Unit = try {
                val page = mine.page()
                runOnUiThread { if (signIn === mine) browse(page) }
                val signedIn = mine.finish();
                { enter(signedIn) }
            } catch (e: IOException) {
                { failed(R.string.unreachable_why) }
            } catch (e: Refused) {
                { failed(R.string.refused_why) }
            }
            mine.close()
            runOnUiThread {
                if (signIn === mine && !isDestroyed) {
                    signIn = null
                    ended()
                }
            }
        }
    }

    private fun enter(signedIn: SignedIn) {
        entering = true
        joined = false
        CookieManager.getInstance().run {
            setCookie(SITE, signedIn.cookie)
            flush()
        }
        // At an address of the site that isn't the house's, so it is never shown or gone back to.
        web.loadDataWithBaseURL("$SITE/_console/app/open", entering(signedIn), "text/html", "utf-8", null)
        // Closes the browser's page, which is on top of this one.
        startActivity(Intent(this, MainActivity::class.java).addFlags(ON_TOP))
    }

    private fun failed(why: Int) = show(R.string.refused, why, R.string.retry, ::signIn)

    private fun show(title: Int, why: Int, go: Int, then: () -> Unit) {
        findViewById<TextView>(R.id.title).setText(title)
        findViewById<TextView>(R.id.why).setText(why)
        findViewById<Button>(R.id.go).run {
            setText(go)
            setOnClickListener { then() }
        }
        panel.visibility = View.VISIBLE
        web.visibility = View.INVISIBLE
    }

    private fun showHouse() {
        panel.visibility = View.GONE
        web.visibility = View.VISIBLE
    }

    private fun offer(words: Int, there: Boolean = true) {
        findViewById<TextView>(R.id.update_words).setText(words)
        findViewById<View>(R.id.update_go).visibility = if (updating) View.GONE else View.VISIBLE
        findViewById<View>(R.id.update).visibility = if (there) View.VISIBLE else View.GONE
    }

    /** One tap. The first time, Android wants the person to let this app install things: that's its own switch. */
    private fun update() {
        if (!packageManager.canRequestPackageInstalls()) {
            val ask = Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:$packageName"))
            @Suppress("DEPRECATION")
            return try { startActivityForResult(ask, LET_INSTALL) } catch (e: ActivityNotFoundException) { say(R.string.no_app) }
        }
        updating = true
        offer(R.string.updating)
        val stopped = {
            runOnUiThread {
                updating = false
                offer(R.string.update_stopped)
            }
        }
        Updates.stopped = stopped
        thread { try { Updates.install(applicationContext) } catch (e: Exception) { stopped() } } // the installer throws more than IOException
    }

    /** The person's own browser, as a page over this one where it can be. */
    private fun browse(address: String) {
        val tab = Bundle().apply { putBinder("android.support.customtabs.extra.SESSION", null) }
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(address)).putExtras(tab))
        } catch (e: ActivityNotFoundException) {
            say(R.string.no_app)
        }
    }

    private fun say(what: Int) = Toast.makeText(this, what, Toast.LENGTH_LONG).show()

    private inner class Pages : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (!request.isForMainFrame) return false
            val address = request.url.toString()
            when (placeOf(address, SITE)) {
                Place.HOUSE -> return false
                Place.SIGN_IN -> {
                    joined = false
                    Push.leave(applicationContext)
                    show(R.string.welcome, R.string.welcome_why, R.string.sign_in, ::signIn)
                }
                Place.BROWSER -> browse(address)
                Place.NOWHERE -> Unit
            }
            return true
        }

        override fun onPageCommitVisible(view: WebView, url: String) {
            if (!lost && signIn == null && placeOf(url, SITE) == Place.HOUSE) showHouse()
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (lost || signIn != null || placeOf(url, SITE) != Place.HOUSE) return
            if (entering) {
                entering = false
                view.clearHistory()
            }
            join()
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) unreachable()
        }

        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            if (error.url == "$SITE/" || error.url == view.url) unreachable()
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            recreate()
            return true
        }

        private fun unreachable() {
            lost = true
            show(R.string.offline, R.string.offline_why, R.string.retry, ::open)
        }
    }

    private inner class Asks : WebChromeClient() {
        /** The house may listen when its person lets this app. Nobody else's page, and nothing but the microphone. */
        override fun onPermissionRequest(request: PermissionRequest) {
            val house = request.origin.toString().trimEnd('/') == SITE
            if (!house || RESOURCE_AUDIO_CAPTURE !in request.resources) return request.deny()
            if (checkSelfPermission(RECORD_AUDIO) == PERMISSION_GRANTED) return request.grant(arrayOf(RESOURCE_AUDIO_CAPTURE))
            microphone = request
            requestPermissions(arrayOf(RECORD_AUDIO), MICROPHONE)
        }

        override fun onShowFileChooser(
            view: WebView, chosen: ValueCallback<Array<Uri>>, asked: FileChooserParams,
        ): Boolean {
            files?.onReceiveValue(null)
            files = chosen
            try {
                @Suppress("DEPRECATION")
                startActivityForResult(asked.createIntent(), FILES)
            } catch (e: ActivityNotFoundException) {
                files = null
                return false
            }
            return true
        }
    }

    override fun onRequestPermissionsResult(code: Int, names: Array<out String>, results: IntArray) {
        val yes = results.firstOrNull() == PERMISSION_GRANTED
        if (code == NOTIFICATIONS && yes) {
            joined = false
            join()
        }
        if (code != MICROPHONE) return
        microphone?.run { if (yes) grant(arrayOf(RESOURCE_AUDIO_CAPTURE)) else deny() }
        microphone = null
    }

    @Deprecated("The one way without a library")
    override fun onActivityResult(code: Int, result: Int, data: Intent?) {
        if (code == LET_INSTALL && packageManager.canRequestPackageInstalls()) return update() // carry on
        if (code != FILES) return
        files?.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(result, data))
        files = null
    }

    companion object {
        const val TO = "to"
        const val ON_TOP = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP
    }
}

/** The browser is done with the sign-in: back to the app, closing the browser's page over it. */
class BackActivity : Activity() {
    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        startActivity(Intent(this, MainActivity::class.java).addFlags(MainActivity.ON_TOP))
        finish()
    }
}
