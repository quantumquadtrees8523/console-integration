package com.quantumquadtrees.console

import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Before
import org.junit.Test
import java.util.Base64

/** Registering with a stand-in for the house that checks what Home Assistant's mobile_app does. */
class HouseTest {
    private val server = MockWebServer()
    private val asked = mutableListOf<Pair<String, String>>()
    private lateinit var house: House
    private lateinit var site: String
    private val access = token("""{"iss": "sign-in-1"}""")
    private val tokens = JSONObject().put("access_token", "old").put("refresh_token", "r&r").put("clientId", "https://site/x")
    private val phone = Phone("id-1", "Console on Pixel 8", null, "Google", "Pixel 8", "15", "fid-1")

    @Before
    fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse {
                val body = request.body.readUtf8()
                asked += request.path!! to body
                val signedIn = request.getHeader("Authorization") == "Bearer $access"
                return when (request.path) {
                    "/auth/token" -> MockResponse().setBody("""{"access_token": "$access", "expires_in": 1800}""")
                    "/api/services" -> MockResponse().setResponseCode(if (signedIn) 200 else 401)
                        .setBody("""[{"domain": "light", "services": {}}, {"domain": "notify", "services": {"mobile_app_console_on_pixel_8": {}}}]""")
                    "/api/mobile_app/registrations" -> MockResponse().setResponseCode(if (signedIn) 201 else 401)
                        .setBody("""{"webhook_id": "w1", "secret": null}""")
                    "/api/webhook/w1" -> MockResponse()
                    else -> MockResponse().setResponseCode(410)
                }
            }
        }
        server.start()
        site = "http://127.0.0.1:${server.port}"
        house = House(site)
    }

    @After
    fun stop() = server.shutdown()

    private fun token(claims: String) = "h.${Base64.getUrlEncoder().withoutPadding().encodeToString(claims.toByteArray())}.s"

    @Test
    fun registersWithTheSignInItsPagesUseAndANameOfItsOwn() {
        val made = house.register(tokens, phone)
        assertEquals("w1" to "Console on Pixel 8 2", made.webhook to made.name) // another Pixel 8 lives here
        assertEquals("grant_type=refresh_token&refresh_token=r%26r&client_id=https%3A%2F%2Fsite%2Fx", asked[0].second)
        val sent = JSONObject(asked.last().second)
        assertEquals("Console on Pixel 8 2", sent.getString("device_name"))
        assertEquals("id-1", sent.getString("device_id"))
        val how = sent.getJSONObject("app_data")
        assertEquals("$site/_console/push", how.getString("push_url"))
        assertEquals("fid-1", how.getString("push_token"))
        assertEquals("sign-in-1", how.getString("console_sign_in"))
    }

    @Test
    fun saysWhatWasTappedWithNoSignIn() {
        house.tapped("w1", "CONSOLE_FIX__1", "t")
        val sent = JSONObject(asked.single().second)
        assertEquals("fire_event", sent.getString("type"))
        assertEquals("mobile_app_notification_action", sent.getJSONObject("data").getString("event_type"))
        assertEquals("CONSOLE_FIX__1", sent.getJSONObject("data").getJSONObject("event_data").getString("action"))
    }

    @Test
    fun hearsThatTheHouseHasLetItGo() {
        assertEquals(410, assertThrows(Refused::class.java) { house.renew("w9", phone, "sign-in-1") }.status)
    }

    @Test
    fun marksAHouseAsTheSiteDoes() { // SHA-256, as relay/app/routes.py `digest`
        assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", House.markOf("abc"))
        for (odd in listOf("", "a.b", "a.%%.c", "a.e30.c")) assertThrows(Refused::class.java) { House.signInOf(odd) }
    }
}
