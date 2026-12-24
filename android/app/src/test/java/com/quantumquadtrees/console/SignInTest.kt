package com.quantumquadtrees.console

import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import java.io.IOException
import java.net.HttpURLConnection
import java.net.Socket
import java.net.URL
import java.net.URLDecoder
import java.security.MessageDigest
import java.util.Base64

/** The sign-in against a stand-in for the site that checks what the real one does (console-relay, main.py). */
class SignInTest {
    private val server = MockWebServer()
    private lateinit var site: String
    private var challenge = ""
    private var stillIn = true

    @Before
    fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest) = answer(request.path!!, request.body.readUtf8())
        }
        server.start()
        site = "http://127.0.0.1:${server.port}"
    }

    @After
    fun stop() = server.shutdown()

    private fun answer(path: String, body: String): MockResponse {
        fun says(status: Int, json: String) = MockResponse().setResponseCode(status).setBody(json)
        return when (path) {
            "/auth/register" -> {
                val back = JSONObject(body).getJSONArray("redirect_uris").getString(0)
                if (Regex("http://127\\.0\\.0\\.1:\\d+/back").matches(back)) says(201, """{"client_id": "$site/auth/client/abc"}""")
                else says(400, "{}")
            }
            "/auth/token" -> {
                val sent = fields(body)
                val hash = MessageDigest.getInstance("SHA-256").digest(sent.getValue("code_verifier").toByteArray())
                val right = sent["code"] == "the code" && sent["client_id"] == "$site/auth/client/abc" &&
                    sent["grant_type"] == "authorization_code" &&
                    Base64.getUrlEncoder().withoutPadding().encodeToString(hash) == challenge
                if (right) says(200, """{"access_token": "a", "refresh_token": "r</script>", "expires_in": 1800}""")
                else says(400, """{"error": "invalid_request"}""")
            }
            "/_console/app/open" ->
                if (stillIn && JSONObject(body).getString("refresh_token") == "r</script>")
                    says(200, """{"ok": true}""").addHeader("Set-Cookie", "__house=h; HttpOnly; Path=/; SameSite=lax; Secure")
                else says(401, "{}")
            else -> says(404, "{}")
        }
    }

    private fun fields(form: String) =
        form.split("&").associate { it.substringBefore("=") to URLDecoder.decode(it.substringAfter("="), "UTF-8") }

    /** The browser, sent to the app's own address with these. */
    private fun comeBack(asked: Map<String, String>, query: String): Int =
        (URL("${asked["redirect_uri"]}?$query").openConnection() as HttpURLConnection).responseCode

    private fun asked(signIn: SignIn): Map<String, String> {
        val page = signIn.page()
        assertTrue(page, page.startsWith("$site/auth/authorize?"))
        return fields(page.substringAfter("?")).also { challenge = it.getValue("code_challenge") }
    }

    @Test
    fun `allowed in the browser, the house opens here`() = SignIn(site).use { signIn ->
        val asked = asked(signIn)
        assertEquals("S256", asked["code_challenge_method"])
        val unused = Socket("127.0.0.1", URL(asked["redirect_uri"]).port) // as Chrome does, ahead of need
        assertEquals(200, comeBack(asked, "code=the+code&state=${asked["state"]}"))
        val signedIn = signIn.finish(1)
        unused.close()
        assertTrue(signedIn.cookie, signedIn.cookie.startsWith("__house=h;"))
        val kept = JSONObject(signedIn.tokens)
        assertEquals(site, kept.getString("hassUrl"))
        assertEquals("$site/auth/client/abc", kept.getString("clientId"))
        assertTrue(kept.getLong("expires") > System.currentTimeMillis() + 1_700_000)
        val page = entering(signedIn)
        assertEquals("a token can't end the script", 1, page.split("</script>").size - 1)
    }

    @Test
    fun `another app's code is not taken`() = SignIn(site).use { signIn ->
        val asked = asked(signIn)
        assertEquals(404, comeBack(asked, "code=theirs&state=guess"))
        assertEquals(404, comeBack(asked, "code=theirs"))
        assertEquals(404, comeBack(asked, "state=${asked["state"]}"))
        assertEquals(200, comeBack(asked, "code=the+code&state=${asked["state"]}"))
        assertFalse(signIn.finish(1).tokens.contains("theirs"))
    }

    @Test
    fun `refused by the house, by the site, or stopped`() {
        SignIn(site).use { signIn ->
            val asked = asked(signIn)
            comeBack(asked, "code=old&state=${asked["state"]}")
            assertThrows(Refused::class.java) { signIn.finish(1) }
        }
        stillIn = false
        SignIn(site).use { signIn ->
            val asked = asked(signIn)
            comeBack(asked, "code=the+code&state=${asked["state"]}")
            assertThrows(Refused::class.java) { signIn.finish(1) }
        }
        val stopped = SignIn(site)
        val asked = asked(stopped)
        stopped.close()
        assertThrows(Refused::class.java) { stopped.finish(1) }
        assertThrows(IOException::class.java) { comeBack(asked, "code=the+code&state=${asked["state"]}") }
    }
}
