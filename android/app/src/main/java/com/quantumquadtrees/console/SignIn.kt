package com.quantumquadtrees.console

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject
import java.io.Closeable
import java.io.IOException
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.net.URL
import java.net.URLDecoder
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** What the window needs to open the house: Home Assistant's sign-in as its pages keep it, and the site's cookie. */
class SignedIn(val tokens: String, val cookie: String)

/** The site or the house said no. Trying again starts over. */
class Refused(what: String) : Exception(what)

/**
 * One sign-in, the way Console on the desktop does it (console-relay, protocol/tunnel.md, "One sign-in"): the
 * person allows this app in their own browser, which comes back to a port open on this phone for just that.
 * The code it brings is useless to any other app that might be listening: it needs the verifier kept here.
 */
class SignIn(private val site: String) : Closeable {
    private val server = ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"))
    private val back = "http://127.0.0.1:${server.localPort}/back"
    private val state = secret()
    private val verifier = secret()
    private val codes = LinkedBlockingQueue<String>()
    private lateinit var clientId: String

    /** The page to open in the browser. */
    fun page(): String {
        val asked = JSONObject().put("redirect_uris", JSONArray().put(back))
        clientId = post("/auth/register", "application/json", asked.toString()).json.text("client_id")
        thread(isDaemon = true) { listen() }
        val challenge = encoded(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        return "$site/auth/authorize?" + form(
            "response_type" to "code",
            "client_id" to clientId,
            "redirect_uri" to back,
            "code_challenge_method" to "S256",
            "code_challenge" to challenge,
            "state" to state,
        )
    }

    /** Waits for the browser to come back, then finishes. */
    fun finish(minutes: Long = 10): SignedIn {
        val code = codes.poll(minutes, TimeUnit.MINUTES)?.ifEmpty { null } ?: throw Refused("no code")
        val trade = form(
            "grant_type" to "authorization_code",
            "code" to code,
            "code_verifier" to verifier,
            "client_id" to clientId,
        )
        val mine = post("/auth/token", "application/x-www-form-urlencoded", trade).json
        val opened = post(
            "/_console/app/open", "application/json",
            JSONObject().put("refresh_token", mine.text("refresh_token")).toString(),
        )
        val cookie = opened.cookies.firstOrNull { it.startsWith("__house=") } ?: throw Refused("no cookie")
        mine.put("expires", System.currentTimeMillis() + mine.optLong("expires_in") * 1000)
            .put("hassUrl", site)
            .put("clientId", clientId)
        return SignedIn(mine.toString(), cookie)
    }

    /** Stops waiting. */
    override fun close() {
        server.close()
        codes.offer("")
    }

    private fun listen() {
        while (true) {
            val browser = try { server.accept() } catch (e: SocketException) { return }
            // Each on its own: browsers open connections they may never use.
            thread(isDaemon = true) { try { browser.use(::answer) } catch (e: IOException) { /* it hung up */ } }
        }
    }

    private fun answer(browser: Socket) {
        browser.soTimeout = 10_000
        val reader = browser.getInputStream().bufferedReader()
        val address = reader.readLine()?.split(" ")?.getOrNull(1) ?: return
        while (!reader.readLine().isNullOrEmpty()) { /* the headers say nothing we need */ }
        val query = address.substringAfter('?', "").split('&').associate {
            it.substringBefore('=') to URLDecoder.decode(it.substringAfter('=', ""), "UTF-8")
        }
        val code = query["code"].orEmpty()
        val ours = address.substringBefore('?') == "/back" && query["state"] == state && code.isNotEmpty()
        val body = (if (ours) DONE else "Not found").toByteArray()
        val head = "HTTP/1.1 ${if (ours) "200 OK" else "404 Not Found"}\r\nContent-Type: text/html; charset=utf-8\r\n" +
            "Content-Length: ${body.size}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nConnection: close\r\n\r\n"
        browser.getOutputStream().run { write(head.toByteArray() + body); flush() }
        if (ours) codes.offer(code)
    }

    private class Answer(val json: JSONObject, val cookies: List<String>)

    private fun post(path: String, type: String, body: String): Answer {
        val call = URL(site + path).openConnection() as HttpURLConnection
        try {
            call.requestMethod = "POST"
            call.connectTimeout = 15_000
            call.readTimeout = 30_000
            call.instanceFollowRedirects = false
            call.doOutput = true
            call.setRequestProperty("Content-Type", type)
            call.outputStream.use { it.write(body.toByteArray()) }
            if (call.responseCode !in 200..299) throw Refused("$path ${call.responseCode}")
            val cookies = call.headerFields.filterKeys { it.equals("Set-Cookie", ignoreCase = true) }.values.flatten()
            return Answer(JSONObject(call.inputStream.bufferedReader().readText()), cookies)
        } catch (e: JSONException) {
            throw Refused("$path answered something else")
        } finally {
            call.disconnect()
        }
    }

    companion object {
        /** The browser's last page. It goes back to the app by itself where the browser lets it, else by the button. */
        val DONE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>You're in</title><style>:root{color-scheme:light dark}body{margin:0;min-height:100vh;display:grid;place-content:center;justify-items:center;gap:24px;
background:light-dark(#f8f3e9,#1c1410);color:light-dark(#2b1f16,#f0eae0);font:18px system-ui}h1{margin:0;font:400 34px Georgia,serif}
a{padding:16px 28px;border-radius:28px;background:light-dark(#3a2a1f,#f0eae0);color:light-dark(#f9f4ec,#201914);text-decoration:none}</style>
<h1>You're in.</h1><a id="on" href="intent://back#Intent;scheme=com.quantumquadtrees.console;package=com.quantumquadtrees.console;end">Back to Console</a>
<script>history.replaceState(null, "", "/done"); location.href = document.getElementById("on").href;</script></html>"""

        private fun JSONObject.text(name: String) = optString(name).ifEmpty { throw Refused("no $name") }
        private fun encoded(bytes: ByteArray) = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
        private fun secret() = encoded(ByteArray(32).also { SecureRandom().nextBytes(it) })
        private fun form(vararg fields: Pair<String, String>) =
            fields.joinToString("&") { (name, value) -> "$name=${URLEncoder.encode(value, "UTF-8")}" }
    }
}

/**
 * The page that hands the window its sign-in, loaded as a page of the site. It empties what another house left
 * behind first, as the site's own switch does.
 */
fun entering(signedIn: SignedIn): String {
    val tokens = JSONObject.quote(signedIn.tokens).replace("<", "\\u003c")
    return """<!doctype html><script>
localStorage.clear(); sessionStorage.clear();
localStorage.setItem("hassTokens", $tokens);
const go = () => location.replace("/");
(window.caches ? caches.keys().then((all) => Promise.all(all.map((key) => caches.delete(key)))) : Promise.resolve()).then(go, go);
</script>"""
}
