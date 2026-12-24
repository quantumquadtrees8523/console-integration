package com.quantumquadtrees.console

import android.app.Instrumentation.ActivityMonitor
import android.app.Instrumentation.ActivityResult
import android.app.NotificationManager
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.view.View
import android.webkit.CookieManager
import android.webkit.WebView
import android.widget.Button
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URL
import java.net.URLDecoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * The app on a real Android, with a stand-in for the site on the phone itself. Build with
 * `-Psite=http://localhost:8377`. The browser is played by the test: it takes the page the app opens and
 * comes back as Chrome would after Allow.
 */
@RunWith(AndroidJUnit4::class)
class AppTest {
    private val run = InstrumentationRegistry.getInstrumentation()
    private val site = MockWebServer()
    private lateinit var app: MainActivity
    private lateinit var browser: ActivityMonitor
    @Volatile private var opened: String? = null
    @Volatile private var registered: String? = null
    @Volatile private var tapped: String? = null

    @Before
    fun start() {
        site.dispatcher = pages
        site.start(InetAddress.getByName("localhost"), 8377)
        // Nobody signed in, whichever test ran first.
        CookieManager.getInstance().removeAllCookies(null)
        for (what in listOf("RECORD_AUDIO", "POST_NOTIFICATIONS"))
            run.uiAutomation.grantRuntimePermission(run.targetContext.packageName, "android.permission.$what")
        Push.leave(run.targetContext)
        Push.address = { "fid" } // Google's push service isn't asked: a test build has none of its ids
        browser = object : ActivityMonitor() {
            override fun onStartActivity(intent: Intent): ActivityResult? {
                if (intent.action != Intent.ACTION_VIEW) return null
                opened = intent.dataString
                return ActivityResult(0, null)
            }
        }
        run.addMonitor(browser)
        val intent = Intent(run.targetContext, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        app = run.startActivitySync(intent) as MainActivity
    }

    @After
    fun stop() {
        run.removeMonitor(browser)
        run.runOnMainSync { app.finish() }
        site.shutdown()
    }

    @Test
    fun signsInOnceAndOpensTheHouse() {
        until("the app's own sign-in") { title() == "Welcome home." }
        picture("1-sign-in")
        tap()
        until("the browser opens") { opened != null }
        assertEquals("Finish in your browser.", title())
        allowInTheBrowser(opened!!)

        // The page is the house's, with its sign-in, its cookie and the microphone.
        until("the house") { page("document.title") == "\"House\"" && shown(R.id.web) && !shown(R.id.panel) }
        val kept = JSONObject(JSONObject("{\"it\":${page("localStorage.getItem('hassTokens')")}}").getString("it"))
        assertEquals("r", kept.getString("refresh_token"))
        until("the microphone") { page("window.mic") == "\"on\"" }
        run.runOnMainSync { assertTrue("nothing before the house to go back to", !web().canGoBack()) }
        picture("2-house")

        // Another site's link is the browser's, and the house stays.
        opened = null
        page("window.open('https://www.home-assistant.io/', '_blank'), 1")
        until("the link in the browser") { opened == "https://www.home-assistant.io/" }
        assertEquals("\"House\"", page("document.title"))

        // Signed out in Home Assistant: the app's sign-in again, never a password page.
        page("location.assign('/auth/authorize?client_id=x'), 1")
        until("the sign-in again") { title() == "Welcome home." && shown(R.id.panel) }
    }

    /** From the sign-in to a notification on the phone, its button and its tap. Google's part is played by the test. */
    @Test
    fun theHouseNotifiesThisPhone() {
        until("the app's own sign-in") { title() == "Welcome home." }
        tap()
        until("the browser opens") { opened != null }
        allowInTheBrowser(opened!!)
        until("the house knows this phone") { registered != null }
        val about = JSONObject(registered!!)
        assertTrue(about.getString("device_name").startsWith("Console on "))
        assertEquals("fid", about.getJSONObject("app_data").getString("push_token"))
        assertEquals("s1", about.getJSONObject("app_data").getString("console_sign_in"))
        val shade = run.targetContext.getSystemService(NotificationManager::class.java)
        until("the webhook, kept") {
            Push.show(run.targetContext, note("w1") + ("message" to "x") + ("tag" to "probe"))
            shade.activeNotifications.any { it.tag == "probe" }
        }

        // Another home's isn't shown; this one's is, with its buttons, and can be taken back.
        Push.show(run.targetContext, note("another") + ("tag" to "other"))
        Push.show(run.targetContext, mapOf("house" to House.markOf("w1"), "tag" to "probe", "message" to "clear_notification"))
        Push.show(run.targetContext, note("w1"))
        until("only ours") { shade.activeNotifications.map { it.tag } == listOf("t") }
        val device = UiDevice.getInstance(run)
        device.openNotification()
        assertNotNull("its words", device.wait(Until.findObject(By.text("Hall sensor stopped answering")), 10_000))
        picture("6-notification")

        // A button tells the house, and the notification goes.
        val made = shade.activeNotifications.single().notification
        assertEquals(listOf("Try to fix", "Show me how"), made.actions.map { it.title.toString() })
        made.actions[0].actionIntent.send()
        until("the house hears it") { tapped != null }
        val data = JSONObject(tapped!!).getJSONObject("data")
        assertEquals("mobile_app_notification_action", data.getString("event_type"))
        assertEquals("CONSOLE_FIX__1", data.getJSONObject("event_data").getString("action"))
        until("it's gone") { shade.activeNotifications.isEmpty() }

        // A tap opens what it's about, in the house.
        Push.show(run.targetContext, note("w1"))
        val again = device.wait(Until.findObject(By.text("Hall sensor stopped answering")), 10_000)
        assertNotNull("in the shade again", again)
        again.click()
        until("its page") { page("location.pathname") == "\"/console-home\"" && app.hasWindowFocus() }

        // Signed out: nothing more from it.
        page("location.assign('/auth/authorize?client_id=x'), 1")
        until("the sign-in again") { title() == "Welcome home." }
        Push.show(run.targetContext, note("w1"))
        Thread.sleep(500)
        assertEquals(0, shade.activeNotifications.size)
    }

    private fun note(webhook: String) = mapOf(
        "house" to House.markOf(webhook), "tag" to "t", "url" to "/console-home",
        "title" to "Hall sensor stopped answering", "message" to "It was last heard from an hour ago.",
        "actions" to """[{"action": "CONSOLE_FIX__1", "title": "Try to fix"}, {"action": "CONSOLE_HOW__1", "title": "Show me how"}]""",
    )

    /** The same with the phone's real browser: Allow is tapped there, and it hands back to the app. */
    @Test
    fun comesBackFromTheRealBrowser() {
        run.removeMonitor(browser)
        until("the app's own sign-in") { title() == "Welcome home." }
        tap()
        val allow = UiDevice.getInstance(run).wait(Until.findObject(By.text("Allow")), 60_000)
        picture("4-browser")
        assertNotNull("the page to allow it, in the browser", allow)
        allow.click()
        until("the house, on top again") { page("document.title") == "\"House\"" && shown(R.id.web) && app.hasWindowFocus() }
        picture("5-back")
        Thread.sleep(3000)
        assertTrue("it stays there", app.hasWindowFocus())
    }

    @Test
    fun saysWhenTheHouseCantBeReached() {
        until("the sign-in") { shown(R.id.panel) }
        site.shutdown()
        run.runOnMainSync { web().loadUrl(BuildConfig.SITE + "/") }
        until("the words for it") { title() == "Can't reach your home." }
        picture("3-offline")
    }

    private fun allowInTheBrowser(address: String) {
        val asked = address.substringAfter("?").split("&")
            .associate { it.substringBefore("=") to URLDecoder.decode(it.substringAfter("="), "UTF-8") }
        val back = URL("${asked["redirect_uri"]}?code=c&state=${asked["state"]}").openConnection() as HttpURLConnection
        assertEquals(200, back.responseCode)
        assertTrue(back.inputStream.bufferedReader().readText().contains("Back to Console"))
    }

    private fun web() = app.findViewById<WebView>(R.id.web)
    private fun shown(id: Int) = app.findViewById<View>(id).visibility == View.VISIBLE
    private fun title() = app.findViewById<TextView>(R.id.title).text.toString()
    private fun tap() = run.runOnMainSync { app.findViewById<Button>(R.id.go).performClick() }

    private fun page(script: String): String? {
        var answer: String? = null
        val done = CountDownLatch(1)
        run.runOnMainSync { web().evaluateJavascript(script) { answer = it; done.countDown() } }
        done.await(10, TimeUnit.SECONDS)
        return answer
    }

    private fun until(what: String, yes: () -> Boolean) {
        val end = System.currentTimeMillis() + 60_000
        while (!yes()) {
            if (System.currentTimeMillis() > end) throw AssertionError("Never came: $what. Title: ${title()}, page: ${page("location.href")}")
            Thread.sleep(200)
        }
    }

    private fun picture(name: String) {
        Thread.sleep(1500)
        val folder = File(run.targetContext.getExternalFilesDir(null), "pictures").apply { mkdirs() }
        File(folder, "$name.png").outputStream().use {
            run.uiAutomation.takeScreenshot().compress(Bitmap.CompressFormat.PNG, 100, it)
        }
    }

    /** Console's site, as far as the app can tell. */
    private val pages = object : Dispatcher() {
        override fun dispatch(request: RecordedRequest): MockResponse {
            val json = MockResponse().addHeader("Content-Type", "application/json")
            return when (request.path!!.substringBefore("?")) {
                "/", "/console-home" ->
                    if ("__house=h" in request.getHeader("Cookie").orEmpty())
                        MockResponse().addHeader("Content-Type", "text/html").setBody(HOUSE)
                    else MockResponse().setResponseCode(303).addHeader("Location", "/sign-in")
                "/auth/authorize" -> {
                    val asked = request.requestUrl!!
                    val back = "${asked.queryParameter("redirect_uri")}?code=c&state=${asked.queryParameter("state")}"
                    MockResponse().addHeader("Content-Type", "text/html")
                        .setBody("""<meta name="viewport" content="width=device-width"><a href="$back" style="font-size:40px">Allow</a>""")
                }
                "/auth/register" -> json.setResponseCode(201).setBody("""{"client_id": "${BuildConfig.SITE}/auth/client/x"}""")
                "/auth/token" -> json.setBody("""{"access_token": "$ACCESS", "refresh_token": "r", "expires_in": 1800}""")
                "/api/services" -> json.setBody("[]")
                "/api/mobile_app/registrations" -> {
                    registered = request.body.readUtf8()
                    json.setResponseCode(201).setBody("""{"webhook_id": "w1"}""")
                }
                "/api/webhook/w1" -> {
                    val said = request.body.readUtf8()
                    if ("fire_event" in said) tapped = said
                    MockResponse()
                }
                "/_console/app/open" -> json.setBody("""{"ok": true}""")
                    .addHeader("Set-Cookie", "__house=h; HttpOnly; Path=/; SameSite=lax")
                else -> MockResponse().setResponseCode(404)
            }
        }
    }
}

/** A token of Home Assistant's, as far as the app reads one: {"iss": "s1"}. */
private const val ACCESS = "h.eyJpc3MiOiAiczEifQ.s"

private const val HOUSE = """<!doctype html><title>House</title><meta name="viewport" content="width=device-width">
<style>body{margin:0;background:#f8f3e9;font:24px serif;color:#2b1f16}header{background:#d97230;padding:16px}</style>
<header>Top of the page</header><p>The house</p>
<script>navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true}}).then(() => { window.mic = "on"; }, (e) => { window.mic = String(e); });</script>"""
