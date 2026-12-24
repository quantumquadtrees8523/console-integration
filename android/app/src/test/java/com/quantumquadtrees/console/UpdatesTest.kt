package com.quantumquadtrees.console

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class UpdatesTest {
    @Test
    fun `offered only when there is a newer one`() {
        assertTrue(newer("""{"code": 3, "name": "0.3.0"}""", 2))
        assertFalse(newer("""{"code": 2, "name": "0.2.0"}""", 2))
        assertFalse(newer("""{"code": 1, "name": "0.1.0"}""", 2))
        for (odd in listOf("", "<html>", "{}", """{"code": "soon"}""")) assertFalse(odd, newer(odd, 2))
    }
}
