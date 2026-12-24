package com.quantumquadtrees.console

import android.app.Instrumentation.ActivityMonitor
import android.app.Instrumentation.ActivityResult
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.view.View
import android.webkit.WebView
import android.widget.Button
import android.widget.TextView
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.ServerSocket
import java.net.URL
import java.net.URLDecoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/**
 * The app on a real Android, with a stand-in for the site on the phone itself. Build with
 * `-Psite=http://localhost:8377`. The browser is played by the test: it takes the page the app opens and
 * comes back as Chrome would after Allow.
 */
@RunWith(AndroidJUnit4::class)
class AppTest {
    private val run = InstrumentationRegistry.getInstrumentation()
    private val site = Site()
    private lateinit var app: MainActivity
    private lateinit var browser: ActivityMonitor
    @Volatile private var opened: String? = null

    @Before
    fun start() {
        run.uiAutomation.grantRuntimePermission(run.targetContext.packageName, "android.permission.RECORD_AUDIO")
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
        site.close()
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

    @Test
    fun saysWhenTheHouseCantBeReached() {
        until("the sign-in") { shown(R.id.panel) }
        site.close()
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
    private class Site {
        private val server = ServerSocket(8377, 50, InetAddress.getByName("localhost"))

        init {
            thread(isDaemon = true) {
                while (true) {
                    val call = try { server.accept() } catch (e: Exception) { return@thread }
                    thread(isDaemon = true) { try { call.use(::answer) } catch (e: Exception) { /* it hung up */ } }
                }
            }
        }

        fun close() = server.close()

        private fun answer(call: java.net.Socket) {
            val reader = call.getInputStream().bufferedReader()
            val path = reader.readLine()?.split(" ")?.get(1) ?: return
            var house = false
            while (true) {
                val line = reader.readLine() ?: return
                if (line.isEmpty()) break
                if (line.startsWith("cookie:", true) && "__house=h" in line) house = true
            }
            val json = "Content-Type: application/json\r\n"
            val (head, body) = when (path.substringBefore("?")) {
                "/" -> if (house) "200 OK\r\nContent-Type: text/html\r\n" to HOUSE else "303 See Other\r\nLocation: /sign-in\r\n" to ""
                "/auth/register" -> "201 Created\r\n$json" to """{"client_id": "http://localhost:8377/auth/client/x"}"""
                "/auth/token" -> "200 OK\r\n$json" to """{"access_token": "a", "refresh_token": "r", "expires_in": 1800}"""
                "/_console/app/open" -> "200 OK\r\n${json}Set-Cookie: __house=h; HttpOnly; Path=/; SameSite=lax\r\n" to """{"ok": true}"""
                else -> "404 Not Found\r\n" to ""
            }
            call.getOutputStream().run {
                write("HTTP/1.1 ${head}Content-Length: ${body.toByteArray().size}\r\nConnection: close\r\n\r\n$body".toByteArray())
                flush()
            }
        }
    }
}

private const val HOUSE = """<!doctype html><title>House</title><meta name="viewport" content="width=device-width">
<style>body{margin:0;background:#f8f3e9;font:24px serif;color:#2b1f16}header{background:#d97230;padding:16px}</style>
<header>Top of the page</header><p>The house</p>
<script>navigator.mediaDevices.getUserMedia({audio: {echoCancellation: true}}).then(() => { window.mic = "on"; }, (e) => { window.mic = String(e); });</script>"""
